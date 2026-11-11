# -*- coding: utf-8 -*-
"""`python -m membus.natural_cli run|judge|confirm|summarize ...` — the stock natural-use board CLI
with our entry registered.
"""
import sys

import membus


def main(argv=None):
    if argv is not None:
        sys.argv = [sys.argv[0]] + list(argv)
    membus.install()
    from bench22 import natural
    natural.main()


if __name__ == "__main__":
    main()
