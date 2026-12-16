"""Payment provider clients.

`RazorpayProvider` talks to the real Razorpay API. `FakeProvider` is a deterministic, *signed*
stand-in for development and automated tests: it never reports success on its own — a payment is
only captured when a correctly HMAC-signed confirmation or webhook arrives, exactly like Razorpay.
Configuration validation forbids the fake provider in staging/production.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import settings
from app.core.exceptions import ServiceUnavailable


@dataclass
class ProviderOrder:
    order_id: str
    amount: int
    currency: str


@dataclass
class ProviderPayment:
    payment_id: str
    order_id: str | None
    status: str  # created | authorized | captured | failed | refunded
    amount: int
    currency: str


class PaymentProvider(Protocol):
    name: str
    public_key: str

    async def create_order(
        self, *, amount: int, currency: str, receipt: str, notes: dict[str, Any]
    ) -> ProviderOrder: ...
    async def fetch_payment(self, payment_id: str) -> ProviderPayment: ...
    async def refund(self, *, payment_id: str, amount: int, notes: dict[str, Any]) -> str: ...
    def verify_checkout_signature(self, *, order_id: str, payment_id: str, signature: str) -> bool: ...
    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool: ...


def _hmac_hex(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


class RazorpayProvider:
    name = "razorpay"
    base_url = "https://api.razorpay.com/v1"

    def __init__(self) -> None:
        self.public_key = settings.RAZORPAY_KEY_ID
        self._auth = (settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if not all(self._auth):
            raise ServiceUnavailable("Payment provider is not configured")
        try:
            async with httpx.AsyncClient(base_url=self.base_url, auth=self._auth, timeout=20) as client:
                resp = await client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ServiceUnavailable("Payment provider unreachable") from exc
        if resp.status_code >= 400:
            raise ServiceUnavailable(f"Payment provider error ({resp.status_code})", details=resp.json())
        return resp.json()

    async def create_order(self, *, amount: int, currency: str, receipt: str, notes: dict[str, Any]) -> ProviderOrder:
        data = await self._request(
            "POST", "/orders",
            json={"amount": amount, "currency": currency, "receipt": receipt[:40],
                  "notes": {k: str(v) for k, v in notes.items()}, "payment_capture": 1},
        )
        return ProviderOrder(order_id=data["id"], amount=data["amount"], currency=data["currency"])

    async def fetch_payment(self, payment_id: str) -> ProviderPayment:
        d = await self._request("GET", f"/payments/{payment_id}")
        return ProviderPayment(d["id"], d.get("order_id"), d["status"], d["amount"], d["currency"])

    async def refund(self, *, payment_id: str, amount: int, notes: dict[str, Any]) -> str:
        d = await self._request("POST", f"/payments/{payment_id}/refund",
                                json={"amount": amount, "notes": {k: str(v) for k, v in notes.items()}})
        return d["id"]

    def verify_checkout_signature(self, *, order_id: str, payment_id: str, signature: str) -> bool:
        expected = _hmac_hex(settings.RAZORPAY_KEY_SECRET, f"{order_id}|{payment_id}".encode())
        return bool(signature) and hmac.compare_digest(expected, signature)

    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool:
        if not settings.RAZORPAY_WEBHOOK_SECRET or not signature:
            return False
        return hmac.compare_digest(_hmac_hex(settings.RAZORPAY_WEBHOOK_SECRET, raw_body), signature)


class FakeProvider:
    """Signed sandbox provider. State lives in-process (tests/dev only)."""

    name = "fake"
    public_key = "fake_key"
    key_secret = "fake_key_secret"
    webhook_secret = "fake_webhook_secret"

    def __init__(self) -> None:
        self.orders: dict[str, ProviderOrder] = {}
        self.payments: dict[str, ProviderPayment] = {}
        self.refunds: dict[str, tuple[str, int]] = {}

    async def create_order(self, *, amount: int, currency: str, receipt: str, notes: dict[str, Any]) -> ProviderOrder:
        order = ProviderOrder(f"order_{uuid.uuid4().hex[:14]}", amount, currency)
        self.orders[order.order_id] = order
        return order

    # --- helpers a test (playing the customer + gateway) uses
    def simulate_capture(self, order_id: str) -> tuple[str, str]:
        order = self.orders[order_id]
        pid = f"pay_{uuid.uuid4().hex[:14]}"
        self.payments[pid] = ProviderPayment(pid, order_id, "captured", order.amount, order.currency)
        return pid, _hmac_hex(self.key_secret, f"{order_id}|{pid}".encode())

    def sign_webhook(self, raw_body: bytes) -> str:
        return _hmac_hex(self.webhook_secret, raw_body)

    async def fetch_payment(self, payment_id: str) -> ProviderPayment:
        if payment_id not in self.payments:
            raise ServiceUnavailable("Unknown payment")
        return self.payments[payment_id]

    async def refund(self, *, payment_id: str, amount: int, notes: dict[str, Any]) -> str:
        rid = f"rfnd_{uuid.uuid4().hex[:14]}"
        self.refunds[rid] = (payment_id, amount)
        return rid

    def verify_checkout_signature(self, *, order_id: str, payment_id: str, signature: str) -> bool:
        expected = _hmac_hex(self.key_secret, f"{order_id}|{payment_id}".encode())
        return bool(signature) and hmac.compare_digest(expected, signature)

    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool:
        return bool(signature) and hmac.compare_digest(_hmac_hex(self.webhook_secret, raw_body), signature)


_provider: PaymentProvider | None = None


def get_payment_provider() -> PaymentProvider:
    global _provider
    if _provider is None:
        if settings.PAYMENT_PROVIDER == "fake":
            if settings.APP_ENV not in ("development", "test"):
                raise RuntimeError("Fake payment provider is not allowed in this environment")
            _provider = FakeProvider()
        else:
            _provider = RazorpayProvider()
    return _provider


def set_payment_provider(provider: PaymentProvider | None) -> None:
    global _provider
    _provider = provider
