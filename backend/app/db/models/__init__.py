"""Import every model module so `Base.metadata` is complete (Alembic, create_all)."""

import importlib
import pkgutil

for _mod in pkgutil.iter_modules(__path__):
    importlib.import_module(f"{__name__}.{_mod.name}")
