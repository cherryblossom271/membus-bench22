# -*- coding: utf-8 -*-
"""Official-entry shim: `from entry import create_system`.

RULES.md / harness/README.md define the adapter itself (`System` with `ingest` / `retrieve`, plus
`mark` / `rewind` for the natural board) and say the evaluator runs the frozen commit from a clean
checkout.  The two supported ways to hand them our system are therefore:

  1. `python -m membus.runner ...` / `python -m membus.natural_cli ...` (thin wrappers that register
     the entry and then call the stock `bench22` CLI) -- no change to the evaluator's tree; or
  2. this module: `create_system(gw)` returns the adapter, for a harness that loads an entry module.

Both return the same object.  The class takes the gateway and never reaches out to it on its own
(the final configuration makes zero system-side model calls).
"""


def create_system(gateway=None):
    """Return the memory system bound to the evaluator's gateway."""
    from membus.system import MembusSystem
    try:
        import membus
        membus.install()          # makes `--system membus-bench22` resolvable for the stock CLI
    except Exception:             # noqa: BLE001
        # `bench22` is not importable here (e.g. someone imported entry.py outside the harness
        # tree).  Registration is only needed for the CLI path, so this is not an error.
        pass
    return MembusSystem(gateway)


def system_name():
    return "membus-bench22"


__all__ = ["create_system", "system_name"]
