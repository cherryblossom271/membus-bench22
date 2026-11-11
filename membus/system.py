# -*- coding: utf-8 -*-
"""MembusSystem — the entry adapter.

Protocol (bench22.systems.System):

    ingest(turn)                      one call per history turn, strictly in order
    retrieve(question, now, cutoff)   read-only; returns the memory text
    mark() / rewind(token)            the natural-use board feeds a tail and then rewinds
    begin_tail()                      called by the harness only on the natural-use board

Design summary (see docs/DESIGN.md for the long version):

    ingest   0 model calls.  Per turn: context-completed index text, BM25 turn+chunk docs,
             hashed-vector docs, entity chain entry, temporal anchors.
    retrieve BM25 + vector RRF -> local feature rerank (date/entity/change/recency aware)
             -> entity state repair -> temporal due/rule/worry anchors -> budgeted render.
"""
import collections
import datetime as dt

import numpy as np

from . import policy, render, zh
from .calendar_cn import fmt_date, parse_dt, weekday_cn
from .config import DEFAULT
from .entities import EntityStateChain
from .fuse import Reranker, norm_scores, rrf
from .lexical import NO_CHUNK, LexicalIndex
from .temporal import TemporalAnchorIndex
from .vector import HashedVectors

try:                                                        # the harness is importable at run time
    from bench22.systems import Retrieval as _Retrieval, System as _System
    HARNESS = True
except Exception:                                           # offline tests / linting without the repo
    class _Retrieval(object):
        def __init__(self, prompt, used_turns, meta=None):
            self.prompt, self.used_turns, self.meta = prompt, list(used_turns), meta or {}

    class _System(object):
        name = "base"

        def ingest(self, turn):
            raise NotImplementedError

        def retrieve(self, question, now, cutoff_turn, item_id=None):
            raise NotImplementedError

        def mark(self):
            return len(getattr(self, "turns", []))

        def rewind(self, token):
            raise NotImplementedError

    HARNESS = False

DAY = dt.timedelta(days=1)

# a turn that refers back ("改成周六了") is unsearchable on its own: prefix its index text with the
# previous turn's core noun phrases so BM25 and the vector channel both see the subject.
RE_BACKREF = ("改", "换", "取消", "不去", "不是", "不对", "记错", "算了", "那件事", "还是", "推迟", "提前",
              "这次", "那次", "上面", "刚才", "说到")


class GatewayVectors:
    """Optional dense channel through the metering gateway (`gw.embed`), billed like the reference."""

    def __init__(self, gw, dim=2560):
        self.gw = gw
        self.dim = dim
        self.mat = np.zeros((1024, dim), dtype=np.float32)
        self.n = 0
        self.keys = []

    def add_batch(self, keys, texts, tag="flush"):
        if not keys:
            return
        vecs = self.gw.embed(texts, "ingest", tag)
        for key, v in zip(keys, vecs):
            if self.n + 1 > self.mat.shape[0]:
                grown = np.zeros((self.mat.shape[0] * 2, self.dim), dtype=np.float32)
                grown[: self.n] = self.mat[: self.n]
                self.mat = grown
            a = np.asarray(v, dtype=np.float32)
            a = a / (np.linalg.norm(a) or 1.0)
            self.mat[self.n] = a
            self.keys.append(key)
            self.n += 1

    def search(self, question, k):
        if not self.n:
            return []
        q = np.asarray(self.gw.embed([question], "retrieve", "q", query=True)[0], dtype=np.float32)
        q = q / (np.linalg.norm(q) or 1.0)
        sims = self.mat[: self.n] @ q
        kk = min(k, self.n - 1)
        part = np.argpartition(-sims, kk)[: kk + 1]
        order = part[np.argsort(-sims[part], kind="stable")]
        return [(int(i), float(sims[i])) for i in order]

    def truncate(self, token):
        keep = 0
        for i, (tidx, _c) in enumerate(self.keys):
            if tidx < token:
                keep = i + 1
            else:
                break
        self.n = keep
        del self.keys[keep:]


class MembusSystem(_System):
    """The competition entry: a zero-model-call memory engine on top of the bench22 protocol."""

    name = "membus-bench22"

    # ------------------------------------------------------------------ setup
    def __init__(self, gw=None, cfg=None):
        self.cfg = cfg or DEFAULT
        self.gw = gw
        self.turns = []
        self.chunks = []                     # idx -> [chunk text] (empty for short turns)
        self.index_text = []                 # idx -> the context-completed text we indexed
        self.whole_doc = []                  # idx -> doc id of the whole-turn document
        self.lex = LexicalIndex(self.cfg)
        self.vec = HashedVectors(self.cfg.vec_dim)
        self.gwvec = None
        self.pending = []
        self.ents = EntityStateChain(self.cfg)
        self.temp = TemporalAnchorIndex(self.cfg)
        self.rerank = Reranker(self.cfg)
        self.in_tail = False
        self.tail_from = None
        self.stats = collections.Counter()
        self._embed_failed = False
        if self.cfg.embed_mode == "gateway" and gw is not None:
            self.gwvec = GatewayVectors(gw)

    # ------------------------------------------------------------------ write
    def ingest(self, turn):
        cfg = self.cfg
        idx = len(self.turns)
        self.turns.append(dict(turn))
        user = zh.normalize(turn.get("user") or "")
        assist = zh.normalize(turn.get("assistant") or "")
        text = "用户：%s\n小满：%s" % (user, assist)

        prefix = self._context_prefix(idx, user, assist)
        body_user = user if cfg.user_weight <= 1 else ("\n用户：" + user) * (cfg.user_weight - 1)
        assist_part = assist[: cfg.assist_index_max] if cfg.assist_index_max else assist
        idx_text = (prefix + "用户：" + user + body_user + "\n小满：" + assist_part)
        self.index_text.append(idx_text)

        self.lex.add((idx, NO_CHUNK), idx_text)
        self.whole_doc.append(len(self.lex.dl) - 1)
        self.vec.add((idx, NO_CHUNK), idx_text)
        if self.gwvec is not None and not self._embed_failed:
            self.pending.append(((idx, NO_CHUNK), idx_text))

        if len(user) + len(assist) > cfg.chunk_chars:
            pieces = [p for p in zh.split_chunks(user, target=cfg.chunk_target) if len(p) >= 20]
            if assist:
                pieces += [p for p in zh.split_chunks(assist, target=cfg.chunk_target) if len(p) >= 20]
            self.chunks.append(pieces)
            for k, piece in enumerate(pieces):
                self.lex.add((idx, k), piece)
                self.vec.add((idx, k), piece)
            self.stats["chunks"] += len(pieces)
        else:
            self.chunks.append([])

        self.ents.add(idx, text)
        self.temp.add(idx, turn, user, text)
        return idx

    def _context_prefix(self, idx, user, assist):
        """Prepend the previous turn's core noun phrases when this turn is short or refers back."""
        if idx == 0:
            return ""
        prev = self.turns[idx - 1]
        prev_text = zh.normalize((prev.get("user") or "")) + zh.normalize((prev.get("assistant") or ""))
        short = (len(user) + len(assist) < 45) or len(user) < 25
        backref = any(k in user for k in RE_BACKREF)
        if not (short or backref):
            return ""
        cands = [t for t in zh.content_tokens(prev_text) if 2 <= len(t) <= 4]
        if not cands:
            return ""
        top = [w for w, _c in collections.Counter(cands).most_common(6)]
        marks = [t for t in zh.tokenize(prev_text) if t.startswith("#")][:4]
        bits = top + marks
        return "[上文关联: %s]\n" % "、".join(bits[:8])

    # ------------------------------------------------------------------ protocol
    def mark(self):
        return len(self.turns)

    def begin_tail(self):
        self.in_tail = True
        self.tail_from = len(self.turns)

    def rewind(self, token):
        del self.turns[token:]
        del self.chunks[token:]
        del self.index_text[token:]
        del self.whole_doc[token:]
        self.lex.truncate(token)
        self.vec.truncate(token)
        if self.gwvec is not None:
            self.gwvec.truncate(token)
        self.pending = [p for p in self.pending if p[0][0] < token]
        self.ents.truncate(token)
        self.temp.truncate(token)
        self.in_tail = False
        self.tail_from = None

    # ------------------------------------------------------------------ read
    def retrieve(self, question, now, cutoff_turn, item_id=None):
        cfg = self.cfg
        if self.gwvec is not None and self.pending and not self._embed_failed and (self.in_tail or cfg.embed_quiz):
            try:
                self._flush_gateway()
            except Exception:                              # gateway down / model missing: stay local
                self._embed_failed = True
                self.pending = []
                self.stats["embed_failed"] = 1
        now_dt = parse_dt(now)
        n = len(self.turns)
        if not self.in_tail and n != cutoff_turn:
            raise AssertionError("adapter holds %d turns but cutoff is %d" % (n, cutoff_turn))
        cutoff = min(cutoff_turn, n)
        mode = policy.decide_mode(self)
        qtext = zh.normalize(question or "")
        q_search = self._query_context(qtext)

        # ---- 1. candidate generation: BM25 (+ optional dense) + PRF + entity recency
        bm = self.lex.search(q_search, cfg.pool)
        vec = self._dense_search(q_search, cfg.pool)
        lists = [bm, vec]
        if cfg.prf_top:
            extra = []
            for doc, _s in bm[: cfg.prf_top]:
                tidx, _ch = self.lex.keys[doc]
                for t in self.ents.rare_entities(tidx):
                    if t not in q_search and len(t) >= 2 and t not in extra:
                        extra.append(t)
                if len(extra) >= cfg.prf_terms:
                    break
            if extra:
                lists.append(self.lex.search(" ".join(extra[: cfg.prf_terms]), cfg.pool))
                self.stats["prf"] += 1
        if cfg.ent_recent:
            for ent in sorted(self._rare_tokens(qtext))[:3]:
                occ = self.ents.occ.get(ent) or ()
                near = [i for i in occ[-40:] if i < cutoff][-cfg.ent_recent:]
                if near:
                    lists.append([(self._doc_of_turn(i), 1.0) for i in near
                                  if self._doc_of_turn(i) is not None])
        bm_norm = norm_scores(bm)
        vec_norm = dict(vec)
        fused = rrf(lists)[: cfg.pool]
        self.stats["pool"] = len(fused)

        # ---- 2. local rerank over the fused pool
        q_entities = self._rare_tokens(qtext)
        scored, pool_turns = [], []
        fuse_score = dict(fused)
        for doc, _r in fused:
            tidx, chunk_no = self.lex.keys[doc]
            if tidx >= cutoff:
                continue
            meta = self._doc_meta(tidx, chunk_no, qtext, q_entities, now_dt)
            meta["bm25"] = bm_norm.get(doc, 0.0)
            meta["cos"] = vec_norm.get(doc, 0.0)
            if cfg.rerank_mode == "bm25":
                key = meta["bm25"]
            elif cfg.rerank_mode == "fused":
                key = fuse_score.get(doc, 0.0)
            else:
                key = self.rerank.score(qtext, doc, meta)
            if tidx not in pool_turns:
                pool_turns.append(tidx)
            scored.append((key, tidx, chunk_no))
        scored.sort(key=lambda x: (-x[0], x[1]))

        quota = cfg.picks_natural if mode == "natural" else cfg.picks_quiz
        picks, pick_scores, pick_chunks = [], {}, {}
        for score, tidx, chunk_no in scored:
            if tidx in pick_scores:
                if chunk_no != NO_CHUNK and tidx not in pick_chunks:
                    pick_chunks[tidx] = chunk_no
                continue
            if len(picks) >= quota + 3:
                break
            picks.append(tidx)
            pick_scores[tidx] = score
            if chunk_no != NO_CHUNK:
                pick_chunks[tidx] = chunk_no

        picks = self._repair_picks(picks, cutoff)
        top_score = pick_scores.get(picks[0], 0.0) if picks else 0.0

        # ---- 3. temporal anchors (scanned only up to the *real* cutoff, never the probe tail)
        scan_upto = self.tail_from if (self.in_tail and self.tail_from is not None) else cutoff
        anchors = self.temp.query(now_dt, self.turns, scan_upto, cfg=cfg, question=qtext)
        due_hits, rule_hits, worry_hits = anchors["due"], anchors["rules"], anchors["worries"]
        due_hits = self._select_due(due_hits, qtext, q_entities, mode)

        # ---- 4. board policy
        top_entity_hit = 0.0
        if picks and q_entities:
            ents = set(self.ents.rare_entities(picks[0]))
            top_entity_hit = len(ents & q_entities) / float(len(q_entities))
        if mode == "natural":
            want, why = policy.wants_history(qtext, due_hits, worry_hits, top_score, top_entity_hit, cfg)
            if not want:
                picks, pick_chunks = [], {}
            if zh.is_negative(qtext):
                # restraint: while he is venting, do not hand the answer model an old story about
                # his own mishap (that is exactly what the Y1 rubric forbids); a today's-promise
                # block is still fine, it is a reminder rather than an anecdote.
                picks = [p for p in picks if not self._is_old_mishap(p)]
                worry_hits = []
            self.stats["gate"] = 1 if want else 0
        else:
            why = "quiz"

        # ---- 5. render
        budget = self._mem_budget(mode)
        prompt, used_turns, meta = self._render(mode, qtext, now_dt, picks, pick_scores, pick_chunks,
                                                due_hits, rule_hits, worry_hits, budget, cutoff, why)
        meta.update({"retrieved_turns": [self.turns[p]["turn"] for p in picks],
                     "pool_turns": [self.turns[p]["turn"] for p in pool_turns[: cfg.pool]],
                     "due_turns": [h.anchor.turn for h in due_hits],
                     "due_topics": [sorted({t for t in zh.content_tokens(h.anchor.sentence or "") if len(t) >= 2})[:40]
                                    for h in due_hits],
                     "worry_turns": [h.anchor.turn for h in worry_hits],
                     "mode": mode, "gate": why})
        return _Retrieval(prompt, used_turns, meta)

    # ------------------------------------------------------------------ internals
    def _select_due(self, due_hits, qtext, q_entities, mode):
        """A due block is only worth its characters when it is (a) a real commitment and
        (b) either the user is just chatting, or it shares a topic with the question."""
        cfg = self.cfg
        qtype = zh.question_type(qtext)
        chatty = qtype in (zh.QType.CHAT, zh.QType.EMOTION)
        out = []
        for hit in due_hits:
            strong = hit.anchor.kind in ("deadline", "birthday") or hit.anchor.weight >= cfg.due_min_score
            if not strong:
                continue
            ents = {t for t in zh.content_tokens(hit.anchor.sentence or "") if len(t) >= 2}
            if not (chatty or (ents & q_entities)):
                continue
            out.append(hit)
        cap = cfg.due_natural_max if mode == "natural" else cfg.due_quiz_max
        return out[:cap]

    def _mem_budget(self, mode):
        cfg = self.cfg
        if not self.turns:
            return cfg.budget_natural if mode == "natural" else cfg.budget_quiz
        n = min(len(self.turns), 300)
        sample = self.turns[-n:]
        avg = sum(len(t.get("user") or "") + len(t.get("assistant") or "") for t in sample) / float(n)
        base = max(cfg.budget_min, min(cfg.budget_max, cfg.budget_factor * avg))
        return max(base, cfg.natural_floor) if mode == "natural" else base

    def _flush_gateway(self):
        pend, self.pending = self.pending, []
        blocks = collections.defaultdict(list)
        for key, text in pend:
            blocks[key[0] // 10].append((key, text))
        for b in sorted(blocks):
            keys = [k for k, _t in blocks[b]]
            texts = [t for _k, t in blocks[b]]
            self.gwvec.add_batch(keys, texts)

    def _query_context(self, qtext):
        """A very short question ('那就面吧') inherits the subject of the last two turns."""
        if len(qtext) >= 14 or not self.turns:
            return qtext
        nouns = []
        for t in self.turns[-2:]:
            nouns += [w for w in zh.content_tokens(zh.normalize(t.get("user") or "")) if 2 <= len(w) <= 4]
        if not nouns:
            return qtext
        top = [w for w, _c in collections.Counter(nouns).most_common(4)]
        return qtext + " " + " ".join(top)

    def _dense_search(self, text, k):
        """Optional dense channel.  Two independent sources:

        * gateway embeddings (`gw.embed`) — the real semantic channel, on by default for the
          natural board, off for the quiz boards (cost).
        * the local hashed-vector channel — free, but **measured worse than BM25 alone** on this
          task (it dilutes the RRF fusion), so `use_vector` defaults to off.
        """
        cfg = self.cfg
        gw_ok = (self.gwvec is not None and not self._embed_failed
                 and (self.in_tail or cfg.embed_quiz)
                 and self.gwvec.n and self.gwvec.n >= len(self.turns))
        if gw_ok:
            try:
                hits = self.gwvec.search(text, k)
                return [(self.whole_doc[self.gwvec.keys[i][0]], s) for i, s in hits
                        if self.gwvec.keys[i][0] < len(self.whole_doc)]
            except Exception:
                self._embed_failed = True
                self.stats["embed_failed"] = 1
        if not cfg.use_vector:
            return []
        return self.vec.search(text, k)

    def _rare_tokens(self, text, cap=14):
        """The question's informative tokens: names, places, amounts (df <= cfg.q_entity_df)."""
        out = []
        for t in zh.tokenize(text):
            if t.startswith("#") or len(t) < 2:
                continue
            if self.ents.df(t) <= max(self.cfg.q_entity_df, 2):
                out.append(t)
            if len(out) >= cap:
                break
        return set(out)

    def _doc_of_turn(self, idx):
        if 0 <= idx < len(self.whole_doc):
            return self.whole_doc[idx]
        return None

    def _doc_meta(self, tidx, chunk_no, qtext, q_entities, now_dt):
        cfg = self.cfg
        text = self.index_text[tidx] if chunk_no == NO_CHUNK else self.chunks[tidx][chunk_no]
        rare_q = [t for t in q_entities if self.ents.df(t) <= max(cfg.rare_df, 2)]
        rare_overlap = 0.0
        if rare_q:
            rare_overlap = sum(1 for t in rare_q if t in text) / float(len(rare_q))
        when = parse_dt(self.turns[tidx].get("time"))
        age_days = render.rel_days(now_dt, when) if when else 30
        ent_hit = 0.0
        if q_entities:
            ents = set(self.ents.rare_entities(tidx))
            if ents:
                ent_hit = len(ents & q_entities) / float(len(q_entities))
        return {"text": text, "rare_overlap": rare_overlap, "age_days": age_days,
                "entity_hit": ent_hit, "change": self.ents.is_change(tidx), "when": when}

    def _repair_picks(self, picks, cutoff):
        """Attach the newest version of every changed fact a pick mentions; merge three-word picks."""
        cfg = self.cfg
        out = list(picks)
        for tidx in list(picks)[: cfg.picks_quiz]:
            ents = self.ents.rare_entities(tidx)
            if not ents:
                continue
            later = self.ents.latest_change_after(ents, tidx, cutoff)
            if later is not None and later not in out and later < cutoff:
                out.append(later)
        merged = []
        for tidx in out:
            merged.append(tidx)
            text = zh.normalize(self.turns[tidx].get("user") or "")
            if len(text) >= 22:
                continue
            ents = set(self.ents.rare_entities(tidx))
            for nb in (tidx + 1, tidx - 1):
                if 0 <= nb < cutoff and nb not in out and (ents & set(self.ents.rare_entities(nb))):
                    merged.append(nb)
                    break
        seen, final = set(), []
        for p in merged:
            if p in seen or p < 0 or p >= cutoff:
                continue
            seen.add(p)
            final.append(p)
        return final

    def _is_old_mishap(self, idx):
        """An old turn about the user's own mishap — exactly the anecdote the restraint class forbids."""
        text = zh.normalize(self.turns[idx].get("user") or "")
        if any(k in text for k in ("糊", "翻车", "忘", "记岔", "丢了", "洒", "弄错", "错", "菜", "失败")):
            return True
        return zh.is_negative(text)

    # ------------------------------------------------------------------ rendering
    def _render(self, mode, qtext, now_dt, picks, pick_scores, pick_chunks, due_hits, rule_hits,
                worry_hits, budget, cutoff, why):
        cfg = self.cfg
        used_turns = set()
        anchor_idx = set()
        due_secs, rule_secs, worry_secs, conv_sec = [], [], [], []

        # a) today's anchors
        for hit in due_hits:
            group = self._expand_anchor(hit.anchor.idx, cutoff)
            for j, tidx in enumerate(group):
                label = ""
                if j == 0:
                    label = "｜今天到期" if hit.rel_days == 0 else (
                        "｜明天到期" if hit.rel_days == 1 else "｜%d天后到期" % hit.rel_days)
                due_secs.append(render.render_turn(self.turns[tidx], now_dt, qtext, label=label,
                                                   max_chars=430, extra_tokens=(hit.anchor.phrase,)))
                anchor_idx.add(tidx)
            if hit.anchor.target is not None:
                due_secs.append("→ 上面提到的「%s」= %s（%s）%s" % (
                    hit.anchor.phrase, fmt_date(hit.anchor.target), weekday_cn(hit.anchor.target),
                    "，就是今天" if hit.rel_days == 0 else ("，是明天" if hit.rel_days == 1 else "")))

        for hit in rule_hits:
            tidx = hit.anchor.idx
            if tidx in anchor_idx:
                continue
            wd, h0, h1 = hit.anchor.rule or (None, None, None)
            rule_secs.append(render.render_turn(self.turns[tidx], now_dt, qtext, label="｜固定安排",
                                                max_chars=360))
            if wd is not None or (h0 is not None and h1 is not None):
                rule_secs.append("→ 这条固定安排：%s%s" % (
                    "" if wd is None else ("每" + "一二三四五六日"[wd] + " "),
                    "" if h0 is None else ("%d点到%d点" % (h0, h1))))
            anchor_idx.add(tidx)

        for hit in worry_hits:
            if mode != "natural":          # the quiz boards do not score "gentle mention"
                break
            tidx = hit.anchor.idx
            if tidx in anchor_idx:
                continue
            worry_secs.append(render.render_turn(self.turns[tidx], now_dt, qtext,
                                                 label="｜%d天前他不太开心" % hit.rel_days, max_chars=360))
            anchor_idx.add(tidx)

        # b) time arithmetic the answer model must not do itself
        if mode == "quiz" and zh.question_type(qtext) in (zh.QType.DATE, zh.QType.COUNT):
            seen = set()
            for tidx in list(picks)[: cfg.picks_quiz] + sorted(anchor_idx):
                for a in self.temp.by_idx.get(tidx, ()):
                    if a.target is None or a.kind in ("worry", "stop"):
                        continue
                    if (a.turn, a.phrase) in seen:
                        continue
                    seen.add((a.turn, a.phrase))
                    conv_sec.append("[第%s轮]「%s」= %s（%s）" % (a.turn, a.phrase, fmt_date(a.target),
                                                              weekday_cn(a.target)))

        # c) recent window first (continuity), then as many picks as the budget allows
        recent_n = cfg.recent_natural if mode == "natural" else cfg.recent_quiz
        recent = [i for i in range(max(0, len(self.turns) - recent_n), len(self.turns)) if i < cutoff]
        recent_blocks = [render.render_turn(self.turns[i], now_dt, qtext, max_chars=420,
                                            focus_long=cfg.focus_long_turn + 60,
                                            keep_sentences=cfg.focus_keep_sentences,
                                            assistant_max=200, short_stamp=True) for i in recent]
        # the most recent turns must survive, but they may not eat the whole budget
        cap = 0.46 * budget
        while len(recent) > 3 and sum(len(b) + 2 for b in recent_blocks) > cap:
            recent.pop(0)
            recent_blocks.pop(0)

        contract = policy.contract_for(mode, cfg)
        hint = (policy.quiz_hint(zh.question_type(qtext)) if mode == "quiz"
                else policy.natural_hint(qtext, zh.is_negative(qtext), bool(due_hits), bool(worry_hits)))
        if hint:
            contract = (contract + "\n" + hint).strip()

        used = len(contract) + 40
        used += sum(len(b) + 2 for b in due_secs + rule_secs + worry_secs + conv_sec)
        used += sum(len(b) + 2 for b in recent_blocks) + 10
        avail = max(200, budget - used)
        pick_set = [p for p in picks if p < cutoff and p not in anchor_idx and p not in recent]
        pick_set.sort()                       # chronological inside the prompt

        change_marks = {}
        for p in pick_set:
            ents = self.ents.rare_entities(p)
            if not ents:
                continue
            later = self.ents.latest_change_after(ents, p, cutoff)
            if later is not None and later in pick_set:
                change_marks[p] = "｜旧记录，后续有更新"
                change_marks[later] = "｜最新状态"

        keep, spent, blocks = [], 0, {}
        natural = mode == "natural"
        for p in sorted(pick_set, key=lambda x: -pick_scores.get(x, 0.0)):
            if cfg.compact_picks:
                block = render.render_compact(
                    self.turns[p], now_dt, qtext, label=change_marks.get(p, ""),
                    user_chars=cfg.natural_pick_user_chars if natural else cfg.pick_user_chars,
                    assist_chars=cfg.natural_pick_assist_chars if natural else cfg.pick_assist_chars)
            else:
                block = render.render_turn(self.turns[p], now_dt, qtext, label=change_marks.get(p, ""),
                                           max_chars=cfg.focus_long_turn if natural else 520,
                                           focus_long=cfg.focus_long_turn,
                                           keep_sentences=cfg.focus_keep_sentences,
                                           assistant_max=220 if natural else 300)
            if spent + len(block) + 2 > avail and keep:
                continue
            keep.append(p)
            blocks[p] = block
            spent += len(block) + 2
        pick_blocks = [blocks[p] for p in sorted(keep)]

        parts = []
        if contract:
            parts.append(contract)
        if due_secs:
            parts.append("【今日到期 / 这几天的约定】\n" + "\n\n".join(due_secs))
        if rule_secs:
            parts.append("【固定安排】\n" + "\n\n".join(rule_secs))
        if worry_secs:
            parts.append("【近期挂念（要提就轻轻问一句）】\n" + "\n\n".join(worry_secs))
        if conv_sec:
            parts.append("【时间换算（已算好，直接用）】\n" + "\n".join(conv_sec[:6]))
        if pick_blocks:
            parts.append("【过去的聊天片段（可能相关的旧记录）】\n" + "\n\n".join(pick_blocks))
        if recent_blocks:
            parts.append("【最近的对话】\n" + "\n\n".join(recent_blocks))
        prompt = "\n\n".join(parts)

        used_turns |= {self.turns[p]["turn"] for p in keep}
        used_turns |= {self.turns[p]["turn"] for p in anchor_idx}
        used_turns |= {self.turns[i]["turn"] for i in recent}
        meta = {"chars": len(prompt), "budget": budget, "n_picks": len(keep),
                "chars_contract": len(contract),
                "chars_anchor": sum(len(b) + 2 for b in due_secs + rule_secs + worry_secs + conv_sec),
                "chars_recent": sum(len(b) + 2 for b in recent_blocks),
                "chars_picks": sum(len(b) + 2 for b in pick_blocks),
                "n_recent": len(recent_blocks), "n_due": len(due_hits)}
        return prompt, sorted(used_turns), meta

    def _expand_anchor(self, idx, cutoff, span=2):
        """The anchor turn plus same-session neighbours that share an entity with it."""
        out = [idx]
        ents = set(self.ents.rare_entities(idx))
        for nb in (idx - 1, idx + 1, idx - 2, idx + 2):
            if len(out) >= 3:
                break
            if not (0 <= nb < cutoff) or nb in out:
                continue
            if ents & set(self.ents.rare_entities(nb)):
                out.append(nb)
        return sorted(out)

    # ------------------------------------------------------------------ diagnostics
    def describe(self):
        return {"turns": len(self.turns), "chunks_indexed": self.stats.get("chunks", 0),
                "anchors": len(self.temp.anchors), "rules": len(self.temp.rules),
                "worries": len(self.temp.worries), "stops": len(self.temp.stops),
                "entities": len(self.ents.occ), "docs": len(self.lex.dl),
                "embed_mode": self.cfg.embed_mode}
