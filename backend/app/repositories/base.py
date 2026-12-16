"""Generic async repository. Module repositories subclass this for model-specific queries."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Generic, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFound
from app.db.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _base_query(self) -> Select[tuple[ModelT]]:
        stmt = select(self.model)
        if hasattr(self.model, "deleted_at"):
            stmt = stmt.where(self.model.deleted_at.is_(None))  # type: ignore[attr-defined]
        return stmt

    async def get(self, id_: int, *, for_update: bool = False) -> ModelT | None:
        stmt = self._base_query().where(self.model.id == id_)  # type: ignore[attr-defined]
        if for_update:
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_or_404(self, id_: int, *, for_update: bool = False, label: str | None = None) -> ModelT:
        obj = await self.get(id_, for_update=for_update)
        if obj is None:
            raise NotFound(f"{label or self.model.__name__} not found")
        return obj

    async def add(self, obj: ModelT) -> ModelT:
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def create(self, **values: Any) -> ModelT:
        return await self.add(self.model(**values))

    async def delete(self, obj: ModelT) -> None:
        await self.session.delete(obj)
        await self.session.flush()

    async def list(
        self, *filters: Any, order_by: Any = None, limit: int = 50, offset: int = 0
    ) -> Sequence[ModelT]:
        stmt = self._base_query().where(*filters)
        if order_by is not None:
            stmt = stmt.order_by(order_by)
        stmt = stmt.limit(limit).offset(offset)
        return (await self.session.execute(stmt)).scalars().all()

    async def count(self, *filters: Any) -> int:
        stmt = select(func.count()).select_from(self._base_query().where(*filters).subquery())
        return int((await self.session.execute(stmt)).scalar_one())
