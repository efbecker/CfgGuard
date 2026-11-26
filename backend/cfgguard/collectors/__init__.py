"""Registro de drivers de coleta. Novos fabricantes: adicione ao REGISTRY ou via entry point
`cfgguard.collectors` (nome → classe)."""
from __future__ import annotations

from importlib.metadata import entry_points

from .base import CollectionError  # noqa: F401
from .fortios_api import FortiOSApiDriver
from .ssh_generic import SshGenericDriver

REGISTRY = {d.name: d for d in (FortiOSApiDriver, SshGenericDriver)}

for ep in entry_points(group="cfgguard.collectors"):
    try:
        REGISTRY[ep.name] = ep.load()
    except Exception:  # noqa: BLE001
        pass


def get_driver(name: str):
    cls = REGISTRY.get(name)
    if cls is None:
        raise CollectionError(f"Driver de coleta desconhecido: {name}")
    return cls()
