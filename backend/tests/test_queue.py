from __future__ import annotations

from app.db.session import SessionLocal
from app.tasks import queue


async def test_session_bound_tasks_wait_for_commit_and_drop_on_rollback():
    queue.SENT.clear()
    async with SessionLocal() as s:
        queue.enqueue("t.rolled_back", 1, session=s)
        assert queue.SENT == []
        await s.rollback()
    async with SessionLocal() as s:
        queue.enqueue("t.committed", 2, session=s)
        assert queue.SENT == []
        await s.commit()
    assert queue.SENT == [("t.committed", (2,), {})]
