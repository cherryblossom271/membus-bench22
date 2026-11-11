# -*- coding: utf-8 -*-
"""`python -m membus.runner ...` — the stock quiz-board runner with our entry registered.

Passes every argument straight through to `bench22.runner.main()`, exactly as

    python -m bench22.runner --release DIR --system membus-bench22 --split dev --run R1
"""
import sys

import membus


def main(argv=None):
    if argv is not None:
        sys.argv = [sys.argv[0]] + list(argv)
    membus.install()
    from bench22 import runner
    runner.main()


if __name__ == "__main__":
    main()
