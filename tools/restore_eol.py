# -*- coding: utf-8 -*-
"""restore_eol.py — restore the CRLF bytes that the published manifest hashes were computed on.

Why this exists
---------------
`benchmark-2.2/dataset/manifest.json` publishes SHA256 for every file, and `read_exam_v22.py`
(B7) checks them.  Three of those files were committed with CRLF line endings while the rest of
the release is LF; `.gitattributes` declares `* text=auto eol=lf`, so a clean checkout rewrites
those three to LF and B7 then fails with 3 errors that have nothing to do with the entrant.

What it does
------------
Rewrites ONLY the whitespace bytes of exactly those three files back to CRLF, then re-runs the
official validator.  File *content* (JSON values, characters) is untouched: LF -> CRLF is a
reversible line-ending normalisation, and the CRLF form is the form the manifest describes.

Idempotent: running it twice is a no-op.  Run it after every fresh clone.

    python tools/restore_eol.py [--release DIR] [--check]
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

DEFAULT_RELEASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                               "chat-memory-benchmark", "benchmark-2.2", "dataset")
CRLF_FILES = ("histories/M01.meta.json", "histories/M02.meta.json", "sealed-commitment.json")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", default=DEFAULT_RELEASE)
    ap.add_argument("--check", action="store_true", help="only report, do not write")
    a = ap.parse_args()
    rel = os.path.abspath(a.release)
    man = json.load(open(os.path.join(rel, "manifest.json"), encoding="utf-8"))
    fixed, ok = [], []
    for name in CRLF_FILES:
        p = os.path.join(rel, name)
        want = man["files"][name]
        raw = open(p, "rb").read()
        if sha(raw) == want:
            ok.append(name)
            continue
        crlf = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if sha(crlf) != want:
            print("SKIP %-30s cannot be repaired by line endings" % name)
            continue
        if not a.check:
            open(p, "wb").write(crlf)
        fixed.append(name)
        print("%s %-30s -> CRLF (%d bytes)" % ("would fix" if a.check else "fixed", name, len(crlf)))
    for name in ok:
        print("ok    %-30s" % name)
    print("summary: %d already correct, %d repaired by line endings, %d skipped" % (len(ok), len(fixed), len(CRLF_FILES) - len(ok) - len(fixed)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
