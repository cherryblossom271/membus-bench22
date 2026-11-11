# -*- coding: utf-8 -*-
"""Dense-ish retrieval channel that costs nothing.

Two options exist for the vector channel:

* `embed_mode="gateway"`: call `gw.embed(...)` on the metering gateway exactly like the reference
  system does.  The quality is real (Qwen3.7 embeddings) but the ingest pass is billed to the run
  and, on the short board, the whole cost budget (C_ref x 0.25) is small enough that embedding the
  history can cost more than the +6 cost bonus it buys back.
* `embed_mode="local"` (default): signed-hash character n-gram vectors, computed with numpy.

The local encoder is not a neural model, but it is the right kind of "dense" channel for this task:
it maps a Chinese turn to a fixed 512-dim unit vector over hashed character unigrams, bigrams and
skip-bigrams, so a query that shares morphology or survives a typo still lands near the right
turns, and its ranking is decorrelated from BM25's exact-token ranking (which is what makes the
RRF fusion worthwhile).  It costs zero yuan and zero network calls.
"""
import zlib

import numpy as np

from .zh import normalize, tokenize

_CJK_LOW = 0x4E00
_CJK_HIGH = 0x9FFF


def _h(token):
    return zlib.crc32(token.encode("utf-8")) & 0xFFFFFFFF


class HashedVectors:
    def __init__(self, dim=512):
        self.dim = dim
        self.mat = np.zeros((2048, dim), dtype=np.float32)
        self.n = 0
        self.keys = []                     # (turn_idx, chunk_no) parallel to rows

    # ------------------------------------------------------------------ encode
    def encode(self, text, extra=None):
        v = np.zeros(self.dim, dtype=np.float32)
        toks = tokenize(text)
        if extra:
            toks = toks + list(extra)
        counts = {}
        for t in toks:
            counts[t] = counts.get(t, 0) + 1
        for t, tf in counts.items():
            hv = _h(t)
            idx = hv % self.dim
            sign = 1.0 if (hv >> 20) & 1 else -1.0
            w = 1.0 + np.log(tf)
            if t.startswith("#"):
                w *= 1.15
            v[idx] += sign * w
        # character skip-bigrams inside CJK runs: cheap fuzzy matching (typos, inserted words)
        s = normalize(text)
        run = ""
        for ch in s:
            if _CJK_LOW <= ord(ch) <= _CJK_HIGH:
                run += ch
                continue
            if len(run) >= 4:
                for i in range(len(run) - 2):
                    bg = run[i] + run[i + 2]
                    hv = _h(bg)
                    v[hv % self.dim] += (1.0 if (hv >> 20) & 1 else -1.0) * 0.45
            run = ""
        if len(run) >= 4:
            for i in range(len(run) - 2):
                hv = _h(run[i] + run[i + 2])
                v[hv % self.dim] += (1.0 if (hv >> 20) & 1 else -1.0) * 0.45
        norm = float(np.linalg.norm(v))
        if norm > 0:
            v /= norm
        return v

    # ------------------------------------------------------------------ write
    def add(self, key, text):
        if self.n + 1 > self.mat.shape[0]:
            grown = np.zeros((self.mat.shape[0] * 2, self.dim), dtype=np.float32)
            grown[: self.n] = self.mat[: self.n]
            self.mat = grown
        self.mat[self.n] = self.encode(text)
        self.keys.append(key)
        self.n += 1
        return self.n - 1

    def truncate(self, token):
        keep = 0
        for i, (tidx, _c) in enumerate(self.keys):
            if tidx < token:
                keep = i + 1
            else:
                break
        self.n = keep
        del self.keys[keep:]

    # ------------------------------------------------------------------ read
    def search(self, text, k, extra=None):
        if not self.n:
            return []
        q = self.encode(text, extra=extra)
        sims = self.mat[: self.n] @ q
        if k >= self.n:
            order = np.argsort(-sims, kind="stable")
        else:
            part = np.argpartition(-sims, k - 1)[:k]
            order = part[np.argsort(-sims[part], kind="stable")]
        return [(int(i), float(sims[i])) for i in order[:k]]
