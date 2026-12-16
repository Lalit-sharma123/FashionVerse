"""Aggregate every module router under /api/v1.

Any module in this package that defines a module-level `router` (APIRouter) is included
automatically, in alphabetical order, so adding a module never requires editing this file.
"""

import importlib
import pkgutil

from fastapi import APIRouter

import app.api.v1 as _pkg

api_router = APIRouter()

for _mod in sorted(pkgutil.iter_modules(_pkg.__path__), key=lambda m: m.name):
    if _mod.name == "router":
        continue
    module = importlib.import_module(f"{_pkg.__name__}.{_mod.name}")
    router = getattr(module, "router", None)
    if isinstance(router, APIRouter):
        api_router.include_router(router)
