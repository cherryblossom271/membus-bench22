# -*- coding: utf-8 -*-
"""offline_eval.py — retrieval-level evaluation of any bench22 system, with **no model calls**.

Why this exists
---------------
The official dev run needs provider keys: it answers with DeepSeek flash and judges with flash, so
`A` cannot be measured without spending money.  What *can* be measured for free — and what the
benchmark itself publishes as the diagnostic next to the score — is **whether the turn a question
depends on actually reached the memory text** (`needed_memory_reached_model_pct`).  This tool
replays the history exactly like `bench22.runner` / `bench22.natural` do (same feeds, same order,
same `mark()/rewind()` protocol), then reports:

  reach_anchor     the answer key's `anchors[].last_turn` appears in the memory text
  reach_evidence   any `evidence_turns` entry appears
  fact_coverage    share of required rubric points whose key tokens are present in the memory text
  distractor       a forbidden/tempting value is present in the memory text (a risk, not a win)
  mem_chars        characters of memory text (the thing the cost term C is made of)
  due_twin         for due_day/no_due twins: fires on the due member AND stays quiet on the control

Every number here is reproducible offline; `docs/RESULTS.md` records what they imply for A/C/S and
says explicitly which parts are measured and which are projected.

    python tools/offline_eval.py --release ../chat-memory-benchmark/benchmark-2.2/dataset \
        --systems membus-bench22,bm25-recent6 --out ../_bench22_out
"""
import argparse
import collections
import json
import os
import re
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def bootstrap_paths(release):
    harness = os.path.join(os.path.dirname(os.path.abspath(release.rstrip("\\/"))), "harness")
    for p in (harness, ROOT):
        if p not in sys.path:
            sys.path.insert(0, p)
    import membus                                   # noqa: F401  (registers nothing yet)
    membus.install()
    from bench22.release import load_histories, load_items, jl   # noqa: F401
    from bench22.systems import REGISTRY
    return load_histories, load_items, jl, REGISTRY


DAY = 86400
RE_TURN = re.compile(r"第(\d+)轮")


# ---------------------------------------------------------------- metric helpers
def key_tokens(text):
    """Tokens a judge would look for: numbers, dates, units, and content words of 2+ chars."""
    out = set()
    for m in re.finditer(r"[0-9]+(?:\.[0-9]+)?", text):
        out.add(m.group(0))
    from membus import zh
    for t in zh.tokenize(text):
        if t.startswith("#"):
            out.add(t)
        elif len(t) >= 2 and not t.startswith("用户") and not t.startswith("小满"):
            out.add(t)
    return out


def unit_ok(rubric, prompt):
    """Is a required rubric point *answerable* from the memory text?

    A point is answerable when the memory text carries its hard facts (numbers / dates / units,
    which a judge checks literally) and at least one of its content words.  Deliberately a ceiling
    proxy for the answer model, not a judge: it never awards credit for a point that is absent.
    """
    req = (rubric or {}).get("required") or []
    if not req:
        return None
    from membus import zh
    got, tot = 0.0, 0
    for line in req:
        toks = zh.tokenize(line)
        hard = {t for t in toks if t[:3] in ("#nu", "#md", "#wd", "#cl", "#do", "#ln", "#rn")}
        words = {t for t in toks if not t.startswith("#") and len(t) >= 2}
        if not hard and not words:
            continue
        tot += 1
        hard_hit = (not hard) or all(t in prompt for t in hard)
        word_hit = sum(1 for t in words if t in prompt)
        if hard_hit and (not words or word_hit >= 1):
            got += 1.0
        elif hard_hit or word_hit >= max(1, len(words) // 2):
            got += 0.5
    return (got / tot) if tot else None


def distractor_hit(rubric, prompt):
    bad = []
    for line in ((rubric or {}).get("forbidden") or []) + ((rubric or {}).get("tempting_fabrications") or []):
        toks = {t for t in key_tokens(line) if t.startswith("#") or any(c.isdigit() for c in t)}
        if toks and all(t in prompt for t in toks):
            bad.append(line[:30])
    return bad


# ---------------------------------------------------------------- quiz boards
def run_quiz(REGISTRY, hist, items, system_name, persona, limit=0):
    system = REGISTRY[system_name](None)
    todo = sorted([i for i in items if i["persona"] == persona], key=lambda x: (x["cutoff_turn"], x["id"]))
    if limit:
        todo = todo[:limit]
    rows, pos = [], 0
    t0 = time.time()
    for it in todo:
        while pos < it["cutoff_turn"]:
            system.ingest(dict(hist[persona][pos]))
            pos += 1
        r = system.retrieve(it["question"], it["now"], it["cutoff_turn"], item_id=it["id"])
        anchors = [a.get("last_turn") for a in (it.get("anchors") or []) if a.get("last_turn")]
        ev = it.get("evidence_turns") or []
        pool = set(r.meta.get("pool_turns") or [])
        rows.append({
            "id": it["id"], "persona": persona, "probe_type": it.get("probe_type"), "kind": it.get("kind"),
            "twin": it.get("twin_id"), "twin_role": it.get("twin_role"),
            "age": it.get("group_age_seconds"),
            "reach_anchor": bool([a for a in anchors if a in r.used_turns]) if anchors else None,
            "pool_anchor": bool([a for a in anchors if a in pool]) if anchors else None,
            "reach_evidence": bool(set(ev) & set(r.used_turns)) if ev else None,
            "anchor_any": (anchors[0] in r.used_turns) if anchors else None,
            "fact_cov": unit_ok(it.get("rubric"), r.prompt),
            "distractor": distractor_hit(it.get("rubric"), r.prompt),
            "chars": len(r.prompt), "used": len(r.used_turns),
            "chars_contract": r.meta.get("chars_contract"), "chars_anchor": r.meta.get("chars_anchor"),
            "chars_recent": r.meta.get("chars_recent"), "chars_picks": r.meta.get("chars_picks"),
            "n_picks": r.meta.get("n_picks"), "n_recent": r.meta.get("n_recent"),
            "due": r.meta.get("due_turns"), "mode": r.meta.get("mode"),
            "due_topics": [t.get("turn") if isinstance(t, dict) else t for t in (r.meta.get("due_topics") or [])],
        })
    return rows, pos, time.time() - t0


def summarize_quiz(rows, name):
    def rate(key, pred=lambda r: True):
        vals = [r[key] for r in rows if r[key] is not None and pred(r)]
        return (100.0 * sum(1 for v in vals if v) / len(vals), len(vals)) if vals else (None, 0)

    by_type = {}
    for t in sorted({r["probe_type"] for r in rows}):
        sub = [r for r in rows if r["probe_type"] == t]
        ra, n = rate("reach_anchor", lambda r: r["probe_type"] == t)
        fc = [r["fact_cov"] for r in sub if r["fact_cov"] is not None]
        by_type[t] = {"n": len(sub), "reach": None if ra is None else round(ra, 1),
                      "fact_cov": round(100 * statistics.mean(fc), 1) if fc else None}
    cov = [r["fact_cov"] for r in rows if r["fact_cov"] is not None]
    reach_all, n1 = rate("reach_anchor")
    reach_ev, n2 = rate("reach_evidence")
    pool_all, _ = rate("pool_anchor")
    chars = [r["chars"] for r in rows]
    return {
        "system": name, "n": len(rows),
        "reach_anchor_pct": None if reach_all is None else round(reach_all, 1), "n_anchor": n1,
        "pool_anchor_pct": None if pool_all is None else round(pool_all, 1),
        "reach_evidence_pct": None if reach_ev is None else round(reach_ev, 1), "n_evidence": n2,
        "fact_cov_pct": round(100 * statistics.mean(cov), 1) if cov else None,
        "distractor_pct": round(100.0 * sum(1 for r in rows if r["distractor"]) / len(rows), 1),
        "mem_chars_mean": round(statistics.mean(chars), 1),
        "mem_chars_p95": sorted(chars)[int(0.95 * (len(chars) - 1))],
        "mix": {k: round(statistics.mean([r.get(k) or 0 for r in rows]), 1)
                for k in ("chars_contract", "chars_anchor", "chars_recent", "chars_picks", "n_picks", "n_recent")},
        "by_type": by_type,
    }


def _flat_topics(value):
    out = set()
    for item in value or []:
        if isinstance(item, (list, tuple)):
            out |= {str(x) for x in item}
        else:
            out.add(str(item))
    return out


def due_twin_check(rows, items_by_id=None):
    """For due_day/no_due twin pairs: does the reminder fire on the due member, and — more
    importantly — does the control stay quiet *about the same topic*?"""
    pairs = collections.defaultdict(dict)
    for r in rows:
        if r.get("twin"):
            pairs[r["twin"]][r.get("twin_role")] = r
    ok = fire = false_fire = 0
    n_pairs = 0
    for tid, mem in pairs.items():
        due_r, ctl_r = mem.get("due"), mem.get("no_due")
        if not (due_r and ctl_r):
            continue
        n_pairs += 1
        fired = bool(due_r.get("due"))
        topic = _flat_topics(due_r.get("due_topics"))
        shared = _flat_topics(ctl_r.get("due_topics")) & topic
        ctl_fire = bool(ctl_r.get("due")) and len(shared) >= 2
        fire += 1 if fired else 0
        false_fire += 1 if ctl_fire else 0
        ok += 1 if (fired and not ctl_fire) else 0
    return {"pairs": n_pairs, "due_fired": fire, "control_false_fire": false_fire, "both_ok": ok}


# ---------------------------------------------------------------- natural board
def run_natural(REGISTRY, hist, probes, keys, system_name, persona):
    system = REGISTRY[system_name](None)
    todo = sorted([p for p in probes if p["persona"] == persona], key=lambda p: (p["cutoff_turn"], p["id"]))
    rows, pos = [], 0
    for p in todo:
        while pos < p["cutoff_turn"]:
            system.ingest(dict(hist[persona][pos]))
            pos += 1
        tok = system.mark()
        if hasattr(system, "begin_tail"):
            system.begin_tail()
        seq = p["cutoff_turn"]
        for t in p.get("tail") or []:
            seq += 1
            system.ingest({"turn": seq, "time": t["time"], "user": t["user"], "assistant": t["assistant"]})
        turns = [p["probe"]] if p["tier"] == "A" else p["script"]
        first = None
        for k, t in enumerate(turns):
            r = system.retrieve(t["user"], t["time"], seq, item_id=p["id"])
            if first is None:
                first = r
            if p["tier"] == "B":
                seq += 1
                system.ingest({"turn": seq, "time": t["time"], "user": t["user"], "assistant": ""})
        system.rewind(tok)
        assert system.mark() == tok, "rewind left residue on " + p["id"]
        key = keys[p["id"]]
        ev = {int(n) for n in RE_TURN.findall(key.get("evidence") or "")}
        rows.append({"id": p["id"], "persona": persona, "tier": p["tier"], "cls": key["class"],
                     "sub": key["subtype"], "not_due": key.get("not_due"),
                     "reached": bool(ev & set(first.used_turns)) if ev else None,
                     "n_ev": len(ev),
                     "old_shown": len([t for t in first.used_turns if t < p["cutoff_turn"]]),
                     "chars": len(first.prompt), "gate": first.meta.get("gate"),
                     "due": first.meta.get("due_turns")})
    return rows


def summarize_natural(rows):
    def pct(xs):
        xs = [x for x in xs if x is not None]
        return round(100.0 * sum(1 for x in xs if x) / len(xs), 1) if xs else None

    xs = [r for r in rows if r["cls"] == "X"]
    ys = [r for r in rows if r["cls"] in ("Y", "N0")]
    return {"n": len(rows),
            "X_evidence_reached_pct": pct([r["reached"] for r in xs]),
            "X4_reached_pct": pct([r["reached"] for r in xs if r["sub"] == "X4"]),
            "X_n": len(xs), "X4_n": len([r for r in xs if r["sub"] == "X4"]),
            "Y_N0_old_shown_mean": round(statistics.mean([r["old_shown"] for r in ys]), 2) if ys else None,
            "Y_N0_with_old_pct": round(100.0 * sum(1 for r in ys if r["old_shown"]) / len(ys), 1) if ys else None,
            "gated_pct": round(100.0 * sum(1 for r in rows if r["gate"] not in (1, "quiz", None)) / len(rows), 1),
            "mem_chars_mean": round(statistics.mean([r["chars"] for r in rows]), 1),
            "by_class": {c: {"n": len([r for r in rows if r["cls"] == c]),
                             "reached": pct([r["reached"] for r in rows if r["cls"] == c]),
                             "old_shown": round(statistics.mean([r["old_shown"] for r in rows if r["cls"] == c]), 2)
                             if [r for r in rows if r["cls"] == c] else None}
                         for c in ("X", "H", "Y", "Z", "N0")},
            }


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", required=True)
    ap.add_argument("--natural", default="")
    ap.add_argument("--systems", default="membus-bench22")
    ap.add_argument("--persona", default="both")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default=os.path.join(ROOT, "..", "_bench22_out"))
    ap.add_argument("--skip-natural", action="store_true")
    ap.add_argument("--natural-only", action="store_true")
    a = ap.parse_args()

    load_histories, load_items, jl, REGISTRY = bootstrap_paths(a.release)
    hist = load_histories(a.release)
    items = [i for i in load_items(a.release) if i.get("split") == "dev"]
    personas = ["M01", "M02"] if a.persona == "both" else [a.persona]
    natdir = a.natural or os.path.join(a.release, "natural")
    probes = jl(os.path.join(natdir, "natural-probes-dev.jsonl"))
    keys = {r["id"]: r for r in jl(os.path.join(natdir, "natural-key-dev.jsonl"))}

    os.makedirs(a.out, exist_ok=True)
    report = {"release": os.path.abspath(a.release), "systems": a.systems.split(","), "boards": {}, "natural": {}}
    for name in a.systems.split(","):
        for persona in personas if not a.natural_only else []:
            rows, fed, secs = run_quiz(REGISTRY, hist, items, name, persona, a.limit)
            summary = summarize_quiz(rows, name)
            summary["due_twin"] = due_twin_check(rows)
            summary["seconds"] = round(secs, 1)
            summary["turns_fed"] = fed
            report["boards"][persona + "/" + name] = summary
            print("[%s] %s  reach=%s fact_cov=%s chars=%s  (%.0fs)" % (
                persona, name, summary["reach_anchor_pct"], summary["fact_cov_pct"],
                summary["mem_chars_mean"], secs), flush=True)
        if not a.skip_natural:
            nrows = []
            for persona in personas:
                nrows += run_natural(REGISTRY, hist, probes, keys, name, persona)
            report["natural"][name] = summarize_natural(nrows)
            s = report["natural"][name]
            print("[natural] %s  X_reach=%s X4=%s Y/N0_old=%s chars=%s" % (
                name, s["X_evidence_reached_pct"], s["X4_reached_pct"], s["Y_N0_with_old_pct"],
                s["mem_chars_mean"]), flush=True)

    path = os.path.join(a.out, "offline_eval.json")
    json.dump(report, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\nwrote", path)


if __name__ == "__main__":
    main()
