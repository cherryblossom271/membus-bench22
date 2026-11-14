# -*- coding: utf-8 -*-
"""membus-bench22 — an independent, MIT-licensed memory engine for 中文陪伴记忆 Benchmark 2.2.

Importing this package never touches the harness.  `install()` registers the entry into
`bench22.systems.REGISTRY` so the stock runner can select it by name:

    import membus
    membus.install()
    python -m bench22.runner --system membus-bench22 --split dev --run mine

or use the shipped wrappers, which do the same thing and are import-safe:

    python -m membus.runner --release ../dataset --system membus-bench22 --split dev --run mine
    python -m membus.natural_cli run --release ../dataset --natural ../dataset/natural \
        --system membus-bench22 --split dev --run mine
"""
from .config import Config, DEFAULT
from .system import MembusSystem

__version__ = "0.10.0"
NAME = "membus-bench22"
ALIASES = ("membus", "membus-lite", "membus-v22")

__all__ = ["MembusSystem", "Config", "DEFAULT", "install", "NAME", "ALIASES", "__version__"]


def install(registry=None):
    """Register the entry (idempotent).  Returns the dict that was written to."""
    if registry is None:
        from bench22 import systems as _systems
        registry = _systems.REGISTRY
    registry[NAME] = lambda gw: MembusSystem(gw)
    for alias in ALIASES:
        registry.setdefault(alias, lambda gw: MembusSystem(gw))
    return registry
