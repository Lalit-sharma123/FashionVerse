"""Test harness: real PostgreSQL (schema created from models), fakeredis, signed fake payments.

Set TEST_DATABASE_URL to point at a disposable database. Each test starts with empty tables.
"""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault(
    "TEST_DATABASE_URL", "postgresql+asyncpg://fashionverse:fashionverse@localhost:55432/fashionverse_test"
)
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ["PAYMENT_PROVIDER"] = "fake"
os.environ["STORAGE_PROVIDER"] = "local"
os.environ["STORAGE_LOCAL_DIR"] = tempfile.mkdtemp(prefix="fv-media-")
os.environ["STORAGE_LOCAL_PRIVATE_DIR"] = tempfile.mkdtemp(prefix="fv-private-")
os.environ["SECRET_KEY"] = "test-secret-key-0123456789abcdef0123456789"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-0123456789abcdef0123456789"
os.environ["BOOTSTRAP_ADMIN_EMAIL"] = ""
os.environ["AI_SERVICE_URL"] = ""
os.environ["OLLAMA_BASE_URL"] = ""
os.environ["LLM_BASE_URL"] = ""
os.environ["QDRANT_URL"] = ""

from collections.abc import AsyncIterator  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from typing import Any  # noqa: E402

import fakeredis  # noqa: E402
import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

import app.db.models  # noqa: E402,F401
from app.core.redis import set_redis  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.integrations.payments import FakeProvider, set_payment_provider  # noqa: E402
from app.main import app  # noqa: E402
from app.services.bootstrap import bootstrap  # noqa: E402
from app.services.rbac import grant_role  # noqa: E402
from app.tasks import queue  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
async def _schema() -> AsyncIterator[None]:
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _clean_state() -> AsyncIterator[None]:
    # DELETE in reverse dependency order is far cheaper than TRUNCATE for near-empty tables.
    async with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())
    set_redis(fakeredis.FakeAsyncRedis(decode_responses=True))
    queue.SENT.clear()
    async with SessionLocal() as s:
        await bootstrap(s)
        await s.commit()
    yield


@pytest.fixture
def payments() -> FakeProvider:
    provider = FakeProvider()
    set_payment_provider(provider)
    yield provider
    set_payment_provider(None)


@pytest.fixture
async def db() -> AsyncIterator[Any]:
    async with SessionLocal() as s:
        yield s
        await s.commit()


@pytest.fixture
async def client(payments: FakeProvider) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1") as c:
        yield c


@dataclass
class TestUser:
    id: int
    username: str
    email: str
    password: str
    access_token: str
    refresh_token: str
    headers: dict[str, str] = field(default_factory=dict)


_counter = {"n": 0}


@pytest.fixture
def make_user(client: AsyncClient):
    """Register a user through the API. `roles` grants extra roles directly (e.g. admin, moderator)."""

    async def _make(
        username: str | None = None, *, account_type: str = "user", roles: tuple[str, ...] = (),
        password: str = "Str0ngPassw0rd!", verify_email: bool = True,
    ) -> TestUser:
        _counter["n"] += 1
        username = username or f"user{_counter['n']}"
        email = f"{username}@example.com"
        resp = await client.post("/auth/register", json={
            "email": email, "username": username, "password": password,
            "display_name": username.title(), "account_type": account_type,
        })
        assert resp.status_code == 201, resp.text
        data = resp.json()
        async with SessionLocal() as s:
            for role in roles:
                await grant_role(s, data["user_id"], role)
            if verify_email:
                await s.execute(text("UPDATE users SET email_verified_at = now() WHERE id = :id"),
                                {"id": data["user_id"]})
            await s.commit()
        return TestUser(id=data["user_id"], username=username, email=email, password=password,
                        access_token=data["access_token"], refresh_token=data["refresh_token"],
                        headers={"Authorization": f"Bearer {data['access_token']}"})

    return _make


async def pay(client: AsyncClient, provider: FakeProvider, user: TestUser, checkout: dict) -> dict:
    """Play the customer + gateway: capture the order and confirm with a valid signature."""
    pid, sig = provider.simulate_capture(checkout["order_id"])
    resp = await client.post(f"/payments/{checkout['payment_id']}/confirm", headers=user.headers,
                             json={"provider_payment_id": pid, "signature": sig})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def make_product(name: str = "Test Jacket", *, brand_owner_id: int | None = None, **fields: Any) -> int:
    """Insert a live catalog product (and, when no brand is given, a throwaway brand-less merchant) for tests that
    only need a real product id to reference."""
    import uuid

    from app.db.models.business import BrandProfile
    from app.db.models.commerce import Merchant, Product

    async with SessionLocal() as s:
        brand_id = merchant_id = None
        if brand_owner_id is not None:
            b = BrandProfile(owner_user_id=brand_owner_id, name=f"Brand {uuid.uuid4().hex[:6]}",
                             slug=f"b-{uuid.uuid4().hex[:10]}")
            s.add(b)
            await s.flush()
            brand_id = b.id
        else:
            m = Merchant(name=f"Shop {uuid.uuid4().hex[:6]}", slug=f"m-{uuid.uuid4().hex[:10]}",
                         website="https://shop.example.com")
            s.add(m)
            await s.flush()
            merchant_id = m.id
        p = Product(name=name, slug=f"p-{uuid.uuid4().hex[:12]}", category="Jackets", price_paise=249_900,
                    product_url="https://shop.example.com/p/1", brand_id=brand_id, merchant_id=merchant_id, **fields)
        s.add(p)
        await s.commit()
        return p.id
