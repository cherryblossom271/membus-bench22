# -*- coding: utf-8 -*-
"""Incremental BM25 over *two* granularities of the same turn.

A long-letter persona writes 300-800 character letters whose topic drifts inside one turn:
a single conversation turn can contain a work problem, a cat, and a promise.  Indexing the whole
turn as one document dilutes every one of those, so a turn longer than `cfg.chunk_chars` is also
indexed as ~180-character sub-turn chunks (each chunk keeps the parent turn id).  Retrieval runs on
both granularities at once; a winning chunk is rendered from its parent turn.

Everything is append-only and truncatable so `rewind(token)` leaves no residue.
"""
import collections
import math

from .zh import tokenize

NO_CHUNK = -1


class LexicalIndex:
    def __init__(self, cfg):
        self.cfg = cfg
        self.dl = []                                    # document lengths
        self.docs = []                                  # token Counter per document
        self.toks = []                                  # the same keys as a frozenset (rerank feature cache)
        self.keys = []                                  # (turn_idx, chunk_no)
        self.post = collections.defaultdict(list)       # token -> [(doc, tf)]
        self.total = 0

    # ------------------------------------------------------------------ write
    def add(self, key, text):
        toks = tokenize(text)
        if not toks:
            toks = ["#empty"]
        doc = len(self.dl)
        cnt = collections.Counter(toks)
        self.dl.append(len(toks))
        self.total += len(toks)
        self.docs.append(cnt)
        self.toks.append(frozenset(cnt))
        self.keys.append(key)
        for w, tf in cnt.items():
            self.post[w].append((doc, tf))
        return doc

    def truncate(self, token):
        keep = 0
        for i, (tidx, _c) in enumerate(self.keys):
            if tidx < token:
                keep = i + 1
            else:
                break
        if keep >= len(self.dl):
            return
        for i in range(len(self.dl) - 1, keep - 1, -1):
            for w in self.docs[i]:
                lst = self.post[w]
                if lst and lst[-1][0] == i:
                    lst.pop()
                if not lst:
                    del self.post[w]
            self.total -= self.dl[i]
        del self.dl[keep:], self.docs[keep:], self.keys[keep:], self.toks[keep:]

    # ------------------------------------------------------------------ read
    def df(self, token):
        return len(self.post.get(token, ()))

    def search(self, query, k, weights=None):
        """Top-k document ids for a query string (or token list)."""
        n_docs = len(self.dl)
        if not n_docs:
            return []
        if isinstance(query, str):
            toks, wts = tokenize(query, with_weights=True)
        else:
            toks, wts = list(query), list(weights or [1.0] * len(query))
        q = collections.defaultdict(float)
        for t, w in zip(toks, wts):
            q[t] += w
        avg = (self.total / n_docs) or 1.0
        k1, b = self.cfg.bm25_k1, self.cfg.bm25_b
        rare_df, rare_boost = self.cfg.rare_df, self.cfg.rare_boost
        sc = collections.defaultdict(float)
        for w, qw in q.items():
            pl = self.post.get(w)
            if not pl:
                continue
            df = len(pl)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            if df <= rare_df:                       # a rare word is what separates two near-identical
                idf *= rare_boost                   # anecdotes; boost it instead of trusting tf
            elif df > 0.3 * n_docs:
                idf *= 0.55                         # 我/的/了-class noise
            qw_eff = qw * idf
            for doc, tf in pl:
                denom = tf + k1 * (1 - b + b * self.dl[doc] / avg)
                sc[doc] += qw_eff * tf * (k1 + 1) / denom
        ranked = sorted(sc.items(), key=lambda x: (-x[1], x[0]))[:k]
        return [(doc, score) for doc, score in ranked]

    def score_of(self, query, docs):
        """BM25 score for a specific doc set (used by the local reranker)."""
        toks, wts = tokenize(query, with_weights=True)
        q = collections.defaultdict(float)
        for t, w in zip(toks, wts):
            q[t] += w
        n_docs = len(self.dl) or 1
        avg = (self.total / n_docs) or 1.0
        k1, b = self.cfg.bm25_k1, self.cfg.bm25_b
        out = collections.defaultdict(float)
        for w, qw in q.items():
            df = self.df(w)
            if not df:
                continue
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            if df <= self.cfg.rare_df:
                idf *= self.cfg.rare_boost
            elif df > 0.3 * n_docs:
                idf *= 0.55
            for doc in docs:
                tf = self.docs[doc].get(w)
                if not tf:
                    continue
                denom = tf + k1 * (1 - b + b * self.dl[doc] / avg)
                out[doc] += qw * idf * tf * (k1 + 1) / denom
        return out
