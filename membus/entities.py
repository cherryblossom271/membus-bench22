# -*- coding: utf-8 -*-
"""EntityStateChain — keeps the *latest* version of every low-frequency entity.

Two failure modes this fixes, both of which the reference systems lose points on:

1. **Changed facts.**  "书架挑了米白的" … 40 turns later … "原木色那个落灰了".  A similarity
   retriever happily returns the old version, the answer model states the stale fact, and the
   judge marks it wrong / a fabrication.  If a later turn carries a change marker *and* shares the
   rare entity, the later turn must be in the prompt, and both must be labelled.
2. **Truncated picks.**  The one turn that names the fact is often a three-word follow-up
   ("改成周六了"); alone it is unanswerable, so the neighbouring turn is merged in.

The chain is built from rare tokens only (df <= cfg.rare_df at query time), so it stays small and
carries information instead of noise.
"""
import bisect
import re

from .zh import content_tokens

CHANGE_RE = re.compile(
    r"(改成|改到|改口|改主意|改主意了|换成|换了|推迟|延后|往后推|提前|取消|不去了|不去了|不办了|作废|不算|"
    r"之前说错|说错了|记错了|其实不是|不是.{0,6}而是|更正|纠正|重来|别再提|不想聊|翻篇|保密|别告诉|"
    r"定下来|最后定|就按|以.{0,4}为准)")


class EntityStateChain:
    def __init__(self, cfg):
        self.cfg = cfg
        self.occ = {}                  # entity -> [turn_idx, ...]
        self.change = {}               # turn_idx -> set(entity)
        self.tokens_by_idx = {}        # turn_idx -> tuple(entity tokens)

    # ------------------------------------------------------------------ write
    def add(self, idx, text):
        toks = []
        seen = set()
        for t in content_tokens(text or ""):
            if len(t) < self.cfg.entity_min_len or t in seen:
                continue
            seen.add(t)
            toks.append(t)
            if len(toks) >= 60:            # a long letter has hundreds; 60 rare ones are plenty
                break
        toks = tuple(sorted(toks))
        self.tokens_by_idx[idx] = toks
        for t in toks:
            self.occ.setdefault(t, []).append(idx)
        if CHANGE_RE.search(text or ""):
            self.change[idx] = set(toks)

    def truncate(self, token):
        for t in list(self.occ):
            lst = [i for i in self.occ[t] if i < token]
            if lst:
                self.occ[t] = lst
            else:
                del self.occ[t]
        self.change = {i: v for i, v in self.change.items() if i < token}
        self.tokens_by_idx = {i: v for i, v in self.tokens_by_idx.items() if i < token}

    # ------------------------------------------------------------------ read
    def df(self, entity):
        return len(self.occ.get(entity, ()))

    def rare_entities(self, idx):
        return [t for t in self.tokens_by_idx.get(idx, ()) if self.df(t) <= max(self.cfg.rare_df, 2)]

    def is_change(self, idx):
        return idx in self.change

    def latest_change_after(self, entities, after, cutoff):
        """The latest turn in (after, cutoff) that changes one of `entities`."""
        best = None
        for ent in entities:
            lst = self.occ.get(ent)
            if not lst:
                continue
            lo = bisect.bisect_right(lst, after)
            for idx in reversed(lst[lo:]):
                if idx >= cutoff:
                    continue
                if idx in self.change and ent in self.change[idx]:
                    if best is None or idx > best:
                        best = idx
                    break
        return best

    def earlier_versions(self, entities, before, cutoff, limit=2):
        """Earlier turns that talk about the same entities (used to show 'old record' + 'latest')."""
        out = []
        for ent in entities:
            lst = self.occ.get(ent, ())
            lo = bisect.bisect_left(lst, 0)
            hi = bisect.bisect_left(lst, before)
            for idx in reversed(lst[lo:hi]):
                if idx not in out:
                    out.append(idx)
                if len(out) >= limit:
                    return sorted(out)
        return sorted(out)
