# FashionVerse backend conventions

Read this before adding a module. Everything here is enforced in review.

## Layout per module `<m>`
| Layer | File | Responsibility |
|---|---|---|
| Models | `app/db/models/<m>.py` | SQLAlchemy 2.0 typed models. Auto-imported by `app/db/models/__init__.py`. |
| Schemas | `app/schemas/<m>.py` | Pydantic v2 request/response models, subclass `app.schemas.common.Schema`. |
| Repositories | `app/repositories/<m>.py` | Query helpers, subclass `BaseRepository` where useful. No business rules. |
| Services | `app/services/<m>.py` | **All business logic**, authorization of ownership, side-effects. Raise `app.core.exceptions.*`. |
| Router | `app/api/v1/<m>.py` exposing `router = APIRouter(prefix=..., tags=[...])` | Thin: parse → call service → return schema. Register in `app/api/v1/router.py`. |
| Tests | `tests/test_<m>.py` | pytest-asyncio against real Postgres; use fixtures in `tests/conftest.py`. |

## Database
* Base classes: `Base`, `IdMixin` (BIGINT identity `id`), `TimestampMixin`, `SoftDeleteMixin` from `app.db.base`.
* **Money is integer paise** in `BigInteger` columns named `*_paise`. Never floats. Rates are basis points (`*_bps`, 10000 = 100%); use `apply_bps()`.
* FKs reference tables by string (`ForeignKey("users.id", ondelete=...)`). Choose `ondelete` deliberately.
* Add `CheckConstraint`s for enums/status columns, `UniqueConstraint`s for natural keys, indexes for every filter/sort used by a list endpoint.
* JSONB only for genuinely flexible data. Use `ARRAY(String)` for tag lists.
* Relationships default to `lazy="raise"`; load explicitly (`selectinload`) — async SQLAlchemy cannot lazy-load.
* The request session (`DbSession`) commits on success and rolls back on error. Services `flush()`; never `commit()`.
* Lock rows with `.with_for_update()` for read-check-write sequences on counters, balances and state machines.

## Auth & permissions
* `Principal` (= `CurrentUser`) dependency: `principal.user`, `principal.id`, `principal.permissions`.
* Gate endpoints with `Depends(require_permissions("campaigns:manage"))` or `principal.require(...)`. Permission codes live in `app/core/permissions.py`; add new ones there (and to role defaults).
* **Ownership is checked in services** (e.g. a brand may only touch its own campaigns). Never trust IDs/roles from the client.
* `OptionalPrincipal` for public endpoints that personalise when signed in.
* Respect blocks (`blocked_users`) and privacy (`user_privacy_settings.is_private`) when exposing user content.

## Cross-cutting services (use, don't reimplement)
* `app.services.notifications.notify(session, user_id=, type=, title=, body=, data=, actor_id=)` — types in `app/db/models/notifications.py`.
* `app.services.audit.audit(...)` — for admin/financial/role changes.
* `app.services.platform_settings.get_setting(session, key)` — fees, splits, limits. **No hardcoded fees/limits/prices.** Add new keys to `DEFAULT_SETTINGS`.
* `app.services.entitlements` — `get_limit`, `has_feature`, `consume(...)` for plan quotas and AI credits.
* `app.services.ledger` — double-entry ledger: `get_account`, `post_transaction`, `transfer`, `balance`. Idempotency keys must be deterministic (e.g. `f"commission-approved:{commission.id}"`). Never store balances.
* `app.services.payments` — `create_payment(...)` + `checkout_payload(payment)`; register fulfilment with `register_payment_handler(purpose, on_captured=..., on_refunded=..., on_failed=...)` at module import. Capture handlers post ledger entries with key `f"payment-captured:{payment.id}"`.
* `app.services.registries` — `register_moderation_target` for reportable content; `register_dispute_subject` for disputable transactions.
* `app.services.bootstrap.register_bootstrap_hook` — idempotent seed data (e.g. default plans).
* `app.integrations.storage.save_image / save_upload` — validated, EXIF-stripped uploads to local/S3.
* `app.tasks.queue.enqueue("task.name", *args)` — background work (recorded, not sent, in tests).
* `app.core.rate_limit.rate_limit(scope, limit=, window_seconds=)` dependency or `hit()`.

## API
* All under `/api/v1`. Plural nouns, `GET` list endpoints paginate: offset via `Pagination` → `Page[T]`; high-volume feeds use cursors → `CursorPage[T]` with `encode_cursor/decode_cursor`.
* Errors are `{"error": {"code", "message", "details", "request_id"}}` — raise `NotFound`, `Forbidden`, `Conflict`, `BadRequest`, `PaymentRequired`.
* Status codes: 201 create, 204 delete (or 200 with body), 202 async accepted.

## Tests
* Fixtures: `client` (httpx, base `/api/v1`), `make_user(username, account_type=, roles=)` → `TestUser(.headers)`, `db` (AsyncSession), `payments` (`FakeProvider`); helper `tests.conftest.pay(client, payments, user, checkout)` completes a signed payment.
* Cover: happy path, permission denial (403), ownership (other user's resource → 403/404), validation, and every money calculation.
