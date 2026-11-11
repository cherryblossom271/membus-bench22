# -*- coding: utf-8 -*-
"""Fusion and the local reranker.

RRF fuses the two retrieval channels without needing comparable scores.  The reranker then applies
the things a *generic* rerank model cannot know: does the candidate carry a date token the question
asks about, is it an entity the question names, is it the newest version of that fact, how old is it.
All weights live in config.py and were tuned on the public dev split with the offline recall harness
(`tools/offline_eval.py`), not on any sealed data.
"""
import math

from .zh import tokenize

RRF_K = 60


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


class Reranker:
    def __init__(self, cfg):
        self.cfg = cfg

    def features(self, question, doc, meta):
        """meta: dict with bm25 (0..1), cos (0..1), rare_overlap, date_hit, age_days, entity_hit, change."""
        c = self.cfg
        q_tokens = set(tokenize(question))
        d_tokens = set(tokenize(meta.get("text", "")))
        date_hit = 0.0
        q_marks = {t for t in q_tokens if t[:3] in ("#md", "#wd", "#cl", "#do", "#ln", "#nu", "#un", "#rn")}
        if q_marks:
            d_marks = {t for t in d_tokens if t[:3] in ("#md", "#wd", "#cl", "#do", "#ln", "#nu", "#un", "#rn")}
            if q_marks & d_marks:
                date_hit = 1.0
        recency = math.exp(-max(0.0, float(meta.get("age_days") or 0.0)) / 45.0)
        return {
            "bm25": meta.get("bm25", 0.0),
            "cos": meta.get("cos", 0.0),
            "rare": meta.get("rare_overlap", 0.0),
            "date": date_hit,
            "recency": recency,
            "entity": meta.get("entity_hit", 0.0),
            "change": 1.0 if meta.get("change") else 0.0,
        }

    def score(self, question, doc, meta):
        c = self.cfg
        f = self.features(question, doc, meta)
        return (c.w_bm25 * f["bm25"] + c.w_vec * f["cos"] + c.w_rare * f["rare"] +
                c.w_date * f["date"] + c.w_recency * f["recency"] + c.w_entity * f["entity"] +
                c.w_change * f["change"])
