"""AnFRoom package.

Legacy environment names from before the Dec 31, 2026 rename are
mirrored onto the current prefix at import (named migration
exception), so existing installs, services and CI secrets keep
working without reconfiguration. New names win when both are set.
"""
import os as _os

for _k, _v in list(_os.environ.items()):
    if _k.startswith("KEVOROOM_"):
        _os.environ.setdefault("ANFROOM_" + _k[len("KEVOROOM_"):], _v)

from .core import Room
__all__ = ["Room"]
__version__ = "0.2.2"
