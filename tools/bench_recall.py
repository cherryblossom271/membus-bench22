# -*- coding: utf-8 -*-
"""bench_recall.py — where is the ceiling?  Recall@K per channel, per probe type.

`offline_eval.py` measures the final prompt.  When the final number is lower than expected it
does not say *where* the loss happened.  This tool answers exactly that, for free:

    BM25@K        is the needed turn inside the retrieval channel's top K at all?
    vector@K      ditto for the hashed-vector channel
    fused@K       ditto after RRF
    rerank@K      ditto after the local feature rerank

If recall@40 is 45 % but recall@400 is 70 %, the problem is *ranking*, not the index — a bigger
pool plus a better ranker pays.  If recall@400 is also ~45 %, the index itself cannot see the
turn (vocabulary gap) and only a semantic channel helps.

    python tools/bench_recall.py --release ../chat-memory-benchmark/benchmark-2.2/dataset \
        --persona M01 --out ../_bench22_out
"""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", required=True)
    ap.add_argument("--persona", default="both")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ks", default="10,40,100,400")
    ap.add_argument("--out", default=os.path.join(ROOT, "..", "_bench22_out"))
    a = ap.parse_args()

    harness = os.path.join(os.path.dirname(os.path.abspath(a.release.rstrip("\\/"))), "harness")
    sys.path.insert(0, harness)
    from bench22.release import load_histories, load_items          # noqa: E402
    from membus import zh                                          # noqa: E402
    from membus.config import Config                               # noqa: E402
    from membus.fuse import rrf                                    # noqa: E402
    from membus.system import MembusSystem                          # noqa: E402

    ks = [int(x) for x in a.ks.split(",")]
    cfg = Config()
    cfg.embed_mode = "local"
    hist = load_histories(a.release)
    items = [i for i in load_items(a.release) if i.get("split") == "dev"]
    personas = ["M01", "M02"] if a.persona == "both" else [a.persona]

    report = {}
    for persona in personas:
        system = MembusSystem(None, cfg)
        todo = sorted([i for i in items if i["persona"] == persona],
                      key=lambda x: (x["cutoff_turn"], x["id"]))
        if a.limit:
            todo = todo[: a.limit]
        pos = 0
        hit = {k: collections.Counter() for k in ("bm25", "vec", "fused", "rerank")}
        tot = collections.Counter()
        by_type = collections.defaultdict(lambda: collections.Counter())
        for it in todo:
            while pos < it["cutoff_turn"]:
                system.ingest(dict(hist[persona][pos]))
                pos += 1
            anchors = [x.get("last_turn") for x in (it.get("anchors") or []) if x.get("last_turn")]
            if not anchors:
                continue
            anchor_idx = {t - 1 for t in anchors}
            q = it["question"]
            bm = system.lex.search(q, max(ks))
            vec = system.vec.search(q, max(ks))
            fused = rrf([bm, vec])[: max(ks)]
            r = system.retrieve(q, it["now"], it["cutoff_turn"], item_id=it["id"])
            used = {t - 1 for t in r.used_turns}

            def turns_of(pairs, k):
                return {system.lex.keys[d][0] for d, _s in pairs[:k]}

            tot["n"] += 1
            pt = it.get("probe_type")
            for name, pairs in (("bm25", bm), ("vec", vec), ("fused", fused)):
                for k in ks:
                    if turns_of(pairs, k) & anchor_idx:
                        hit[name][k] += 1
                        by_type[pt][name + "@" + str(k)] += 1
            for k in ks:
                pass
            # rerank = what the renderer actually got
            if used & anchor_idx:
                hit["rerank"][0] += 1
                by_type[pt]["final"] += 1

        n = tot["n"] or 1
        out = {"n": n,
               "bm25": {str(k): round(100.0 * hit["bm25"][k] / n, 1) for k in ks},
               "vec": {str(k): round(100.0 * hit["vec"][k] / n, 1) for k in ks},
               "fused": {str(k): round(100.0 * hit["fused"][k] / n, 1) for k in ks},
               "final_prompt": round(100.0 * hit["rerank"][0] / n, 1),
               "by_type": {t: {k: v for k, v in c.items()} for t, c in sorted(by_type.items())}}
        report[persona] = out
        print("\n[%s] n=%d" % (persona, n))
        for name in ("bm25", "vec", "fused"):
            print("  %-6s " % name + "  ".join("K=%s:%.1f%%" % (k, out[name][str(k)]) for k in ks))
        print("  final prompt: %.1f%%" % out["final_prompt"])
        print("  by type (bm25@400 / fused@40 / final):")
        for t, c in sorted(by_type.items()):
            print("    %-26s %5.1f  %5.1f  %5.1f" % (
                t, 100.0 * c.get("bm25@400", 0) / max(1, sum(1 for i in todo if i.get("probe_type") == t)),
                100.0 * c.get("fused@40", 0) / max(1, sum(1 for i in todo if i.get("probe_type") == t)),
                100.0 * c.get("final", 0) / max(1, sum(1 for i in todo if i.get("probe_type") == t))))

    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, "recall_ceiling.json")
    json.dump(report, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\nwrote", path)


if __name__ == "__main__":
    main()
