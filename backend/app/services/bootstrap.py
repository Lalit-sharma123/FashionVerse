"""Startup bootstrap: idempotent seeding of RBAC and module defaults (e.g. subscription plans).

Modules add async hooks with `register_bootstrap_hook`; they run in registration order.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.rbac import bootstrap_rbac

BootstrapHook = Callable[[AsyncSession], Awaitable[None]]
_HOOKS: list[BootstrapHook] = []


def register_bootstrap_hook(hook: BootstrapHook) -> BootstrapHook:
    _HOOKS.append(hook)
    return hook


async def bootstrap(session: AsyncSession) -> None:
    await bootstrap_rbac(session)
    for hook in _HOOKS:
        await hook(session)
