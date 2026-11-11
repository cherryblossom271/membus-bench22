# -*- coding: utf-8 -*-
"""stub_gateway.py — a *local stand-in* for `bench22.gateway`, for offline protocol testing.

There are no provider keys in this checkout, so the official gateway cannot answer a single call.
This stub speaks the same three routes with the same request/response shapes and the same ledger
schema, so the official `runner.py` / `natural.py` can be exercised end-to-end (ingest order,
`mark()/rewind()`, the leak sentinel, tail contamination) without spending money and **without any
model quality claim whatsoever**:

  * `/v1/embeddings`  -> deterministic signed-hash vectors (2560-d, the same width the real model
                         returns), so the embedding *code path* is exercised
  * `/v1/rerank`      -> token-overlap score, so the rerank path is exercised
  * `/v1/chat/completions` -> a fixed sentence that says it is a stub; the judge output is therefore
                         meaningless, which is why this tool never produces a score

It also writes the same `spend-ledger.jsonl` rows (prices from prices.json) so `summary.json` gets a
C figure with the real price table — useful to check that our *memory text* stays in budget, since
that part is priced by characters, exactly like the real run.

    python tools/stub_gateway.py --port 18877
    set OPENAI_BASE_URL=http://127.0.0.1:18877/v1
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.environ.get("BENCH22_HOME") or os.path.join(os.path.dirname(HERE), "..",
                                                      "chat-memory-benchmark", "benchmark-2.2")
PRICES = json.load(open(os.path.join(BENCH, "harness", "bench22", "prices.json"), encoding="utf-8"))
DIM = 2560
STUB_ANSWER = "（离线桩网关：这一条不是模型回答，只用于验证协议与成本口径。）"
LOCK = threading.Lock()


def price_cny(model, tin, tout):
    p = PRICES["models"].get(model) or PRICES["models"]["deepseek-v4.1-flash"]
    return (tin * p["in_per_mtok"] + tout * p.get("out_per_mtok", 0)) / 1e6


def estimate_tokens(text):
    return max(1, int(len(text or "") * 0.7))


def embed_one(text):
    v = [0.0] * DIM
    toks = re.findall(r"[\u4e00-\u9fff]|[A-Za-z]+|[0-9]+", text or "")
    for i, t in enumerate(toks):
        h = zlib.crc32(t.encode("utf-8"))
        v[h % DIM] += 1.0 if (h >> 17) & 1 else -1.0
        if i + 1 < len(toks):
            h2 = zlib.crc32((t + toks[i + 1]).encode("utf-8"))
            v[h2 % DIM] += 0.7 if (h2 >> 17) & 1 else -0.7
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    ledger_path = None

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _record(self, route, model, tin, tout, meta):
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **meta, "entry": True, "route": route, "model": model,
               "in_tokens": tin, "out_tokens": tout, "cost_cny": round(price_cny(model, tin, tout), 8),
               "real_cny": 0.0, "cached": False, "seconds": 0.0, "stub": True}
        with LOCK:
            with open(self.ledger_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def do_GET(self):
        if self.path.startswith("/v1/usage"):
            tot = {}
            if os.path.exists(self.ledger_path):
                for line in open(self.ledger_path, encoding="utf-8"):
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    t = tot.setdefault(r.get("phase", "?"), {"calls": 0, "cny": 0.0})
                    t["calls"] += 1
                    t["cny"] += r.get("cost_cny", 0.0)
            return self._send(200, {"stub": True, "real_usd_total": 0.0, "phases": tot})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        meta = {"run": self.headers.get("X-Bench-Run", ""), "system": self.headers.get("X-Bench-System", ""),
                "phase": self.headers.get("X-Bench-Phase", "unknown"), "tag": self.headers.get("X-Bench-Tag", "")}
        if self.path == "/v1/chat/completions":
            tin = estimate_tokens(json.dumps(body.get("messages"), ensure_ascii=False))
            self._record("chat", "deepseek-v4.1-flash", tin, 20, meta)
            return self._send(200, {"id": "stub", "model": body.get("model", "stub"),
                                    "choices": [{"index": 0, "message": {"role": "assistant", "content": STUB_ANSWER},
                                                 "finish_reason": "stop"}],
                                    "usage": {"prompt_tokens": tin, "completion_tokens": 20, "total_tokens": tin + 20}})
        if self.path == "/v1/embeddings":
            texts = body.get("input") or []
            if isinstance(texts, str):
                texts = [texts]
            tin = sum(estimate_tokens(t) for t in texts)
            self._record("embed", body.get("model", "stub-embed"), tin, 0, meta)
            return self._send(200, {"object": "list", "model": body.get("model", "stub-embed"),
                                    "usage": {"total_tokens": tin, "prompt_tokens": tin},
                                    "data": [{"index": i, "embedding": embed_one(t)} for i, t in enumerate(texts)]})
        if self.path == "/v1/rerank":
            docs = body.get("documents") or []
            q = set(re.findall(r"[\u4e00-\u9fff]|[A-Za-z]+|[0-9]+", body.get("query") or ""))
            tin = estimate_tokens(body.get("query") or "") + sum(estimate_tokens(d) for d in docs)
            self._record("rerank", body.get("model", "stub-rerank"), tin, 0, meta)
            res = []
            for i, d in enumerate(docs):
                dt = set(re.findall(r"[\u4e00-\u9fff]|[A-Za-z]+|[0-9]+", d or ""))
                score = (len(q & dt) / float(len(q) or 1))
                res.append({"index": i, "relevance_score": score})
            res.sort(key=lambda x: -x["relevance_score"])
            return self._send(200, {"model": body.get("model", "stub-rerank"),
                                    "usage": {"total_tokens": tin, "prompt_tokens": tin}, "results": res})
        self._send(404, {"error": "unknown route"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18877)
    ap.add_argument("--ledger", default=os.path.join(BENCH, "runs", "bench22", "spend-ledger.jsonl"))
    a = ap.parse_args()
    os.makedirs(os.path.dirname(a.ledger), exist_ok=True)
    H.ledger_path = a.ledger
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    srv.daemon_threads = True
    print("stub gateway on 127.0.0.1:%d  ledger=%s  (NO model quality: protocol tests only)" % (a.port, a.ledger),
          flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
