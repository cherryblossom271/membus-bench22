# -*- coding: utf-8 -*-
"""Fusion and the local reranker.

RRF fuses the retrieval channels without needing comparable scores.  The reranker then applies what
a *generic* rerank model cannot know: does the candidate carry the date the question asks about, is
it the entity the question names, is it the newest version of that fact, how old is it, how much of
the question does it actually cover.

The score is a plain linear combination of named features, `score = sum(w[f] * f)`.  The default
weights are hand-set in `config.py`; `tools/fit_rerank.py` fits them on the public dev split and
writes `weights-v1.json`, which `Config.rerank_weights` can point at.  Because the feature set is
named and fixed, a learned weight vector is auditable — no hidden model, no per-persona data.
"""
import json
import math
import os

from .zh import tokenize

RRF_K = 60
MARKS = ("#md", "#wd", "#cl", "#do", "#ln", "#nu", "#un", "#rn")

# every feature the reranker knows; a weight vector must cover exactly these
FEATURES = ("bm25", "cos", "rrf", "rare", "entity", "date", "num", "qcov",
            "recency", "lage", "change", "chunk", "len", "dfmin", "nameov")


def rrf(lists, k=RRF_K):
    """Reciprocal rank fusion; `lists` is a list of [(doc, score), ...] already ranked."""
    sc = {}
    for ranked in lists:
        for rank, (doc, _s) in enumerate(ranked):
            sc[doc] = sc.get(doc, 0.0) + 1.0 / (k + rank + 1)
    return sorted(sc.items(), key=lambda x: (-x[1], x[0]))


def norm_scores(pairs):
    if not pairs:
        return {}
    top = max(s for _d, s in pairs) or 1.0
    return {d: s / top for d, s in pairs}


def default_weights(cfg):
    return {"bm25": cfg.w_bm25, "cos": cfg.w_vec, "rrf": 0.0, "rare": cfg.w_rare,
            "entity": cfg.w_entity, "date": cfg.w_date, "num": 0.0, "qcov": 0.0,
            "recency": cfg.w_recency, "lage": 0.0, "change": cfg.w_change,
            "chunk": 0.0, "len": 0.0, "dfmin": 0.0, "nameov": 0.0}


def load_weights(path, base):
    """Overlay a learned weight file on top of the hand weights (missing keys keep the default).

    A missing/broken weight file must never take the run down: the graded run is one shot, and the
    hand weights are a working configuration.  The failure is recorded instead (`Reranker.load_error`).
    """
    w = dict(base)
    if not path:
        return w
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return w
    for k, v in (got.get("weights") or got).items():
        if k in w:
            w[k] = float(v)
    return w


class Reranker:
    def __init__(self, cfg):
        self.reload(cfg)
        self._q = (None, None, None, None)    # (question, tokens, marks, content)

    def reload(self, cfg):
        """Re-read the weights (used when a fitting experiment swaps the config in place)."""
        self.cfg = cfg
        self.base = default_weights(cfg)
        path = getattr(cfg, "rerank_weights", "")
        self.w = load_weights(path, self.base)
        self.loaded = bool(path) and self.w != self.base
        self.load_error = None
        if path and not self.loaded:
            full = path if os.path.isabs(path) else os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
            if os.path.exists(full):
                self.load_error = "weights file did not change any weight: " + full
            else:
                self.load_error = "weights file missing, hand weights in use: " + full

    # ------------------------------------------------------------------ features
    def _question(self, question):
        if self._q[0] != question:
            toks = set(tokenize(question))
            marks = {t for t in toks if t[:3] in MARKS}
            content = {t for t in toks if not t.startswith("#") and len(t) == 2}
            self._q = (question, toks, marks, content)
        return self._q[1], self._q[2], self._q[3]

    def features(self, question, doc, meta):
        """One named feature vector per candidate document."""
        q_tokens, q_marks, q_content = self._question(question)
        toks = meta.get("tokens")
        if toks is None:                       # fall back to tokenising the rendered text
            toks = set(tokenize(meta.get("text", "")))
        else:
            toks = set(toks)
        d_marks = {t for t in toks if t[:3] in MARKS} if q_marks else set()
        date_hit = 1.0 if (q_marks & d_marks) else 0.0
        num_hit = (len(q_marks & d_marks) / float(len(q_marks))) if q_marks else 0.0
        qcov = (len(q_content & toks) / float(len(q_content))) if q_content else 0.0
        age = max(0.0, float(meta.get("age_days") or 0.0))
        return {
            "bm25": float(meta.get("bm25", 0.0)),
            "cos": float(meta.get("cos", 0.0)),
            "rrf": float(meta.get("rrf", 0.0)),
            "rare": float(meta.get("rare_overlap", 0.0)),
            "entity": float(meta.get("entity_hit", 0.0)),
            "date": date_hit,
            "num": num_hit,
            "qcov": qcov,
            "recency": math.exp(-age / 45.0),
            "lage": math.log1p(age) / 6.0,
            "change": 1.0 if meta.get("change") else 0.0,
            "chunk": 1.0 if meta.get("is_chunk") else 0.0,
            "len": min(1.0, len(meta.get("text") or "") / 400.0),
            "dfmin": float(meta.get("dfmin", 0.0)),
            "nameov": float(meta.get("name_overlap", 0.0)),
        }

    def score(self, question, doc, meta, feats=None):
        f = feats if feats is not None else self.features(question, doc, meta)
        w = self.w
        return sum(w[k] * f[k] for k in FEATURES)
