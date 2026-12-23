"""CHRONICLE investigator.

Importing this package installs an import guard: the investigator must never reach the fault
injectors of the platform it investigates.
"""
import importlib.abc
import sys

_FORBIDDEN = ("chronicle_platform.faults", "chronicle_platform.scenarios")


class _FaultImportGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == f or fullname.startswith(f + ".") for f in _FORBIDDEN):
            caller = sys._getframe(1)
            # walk up to see whether an investigator module triggered the import
            while caller is not None:
                mod = caller.f_globals.get("__name__", "")
                if mod.startswith("investigator"):
                    raise ImportError(f"CHRONICLE isolation: investigator may not import {fullname}")
                caller = caller.f_back
        return None


if not any(isinstance(f, _FaultImportGuard) for f in sys.meta_path):
    sys.meta_path.insert(0, _FaultImportGuard())
