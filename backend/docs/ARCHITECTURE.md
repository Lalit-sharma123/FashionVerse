# Architecture

## System view

```mermaid
flowchart LR
  web[Next.js web] & mobile[Expo app] --> nginx
  nginx -->|/api, /ws| api[FastAPI api x N]
  nginx -->|/media| media[(public media volume or CDN)]
  api --> pg[(PostgreSQL 16)]
  api --> redis[(Redis)]
  api -->|enqueue after commit| redis
  redis --> worker[Celery workers: default, notifications, ai]
  beat[Celery beat] --> redis
  worker --> pg
  api & worker --> s3[(S3: public bucket + private bucket)]
  api & worker -.optional.-> ai[ai_service: CLIP, YOLO, RMBG, try-on]
  api -.optional.-> ollama[Ollama LLM]
  api & worker -.optional.-> qdrant[(Qdrant)]
  api <-->|orders, checkout verify, webhooks| rzp[Razorpay]
  worker --> smtp[SMTP / SMS / Expo push]
```

Responsibilities:
- **API processes** are stateless. They keep nothing in memory beyond request scope, so they scale horizontally.
- **Redis** is shared state: rate limits, caches, presence, feed snapshots, WebSocket fan-out (`user:{id}:events` pub/sub) and the Celery broker.
- **PostgreSQL** is the system of record.

## Modules

Each module owns its models, service, schemas, router and tests. Modules talk to each other through service functions or the registries described below, never by reaching into another module's tables for writes.

| Area | Models | Main services |
|---|---|---|
| Identity and auth | identity | auth, rbac, audit, privacy (export, erasure) |
| Profiles and graph | identity, follows | profiles, follows (block, mute, close friends), verification |
| Social | social | posts, engagement, feed, explore |
| Fashion | wardrobe, outfits, communities, challenges | wardrobe, outfits, planner, communities, challenges, battles, badges, leaderboards |
| AI | ai | ai_stylist, ai_wardrobe, visual_search, try_on, ai_usage |
| Marketplace | business, marketplace | creators, brands, agencies, campaigns, collaborations, media_kits |
| Commerce | commerce, affiliates | products, catalog_search, merchants, affiliates, commission_rules, click_fraud |
| Stylists and messaging | stylists, messaging | stylists, availability, bookings, messaging, presence, realtime/ws |
| Monetisation | subscriptions, billing, payouts, ads | subscriptions, invoices, ai_credit_packs, earnings, payouts, ads, entitlements |
| Money core | payments, ledger | payments, ledger |
| Trust and safety | moderation | moderation, text_moderation, disputes, support |
| Platform | platform, notifications, analytics | platform_settings, notifications, analytics, search |

### Extension points (`app/services/registries.py`)

The extension points below exist so that modules depend on one another only one way:

| Registry | Registered by | Used by |
|---|---|---|
| Moderation targets | posts, comments, community threads and comments, products, … (`owner_of`, `hide`, `restore`) | The moderation queue, which acts on any content type without knowing its tables |
| Dispute subjects | collaborations, bookings | Disputes, which can then refund or release through the owning module |
| Feed injectors | ads | The feed, which merges sponsored slots and labels them |
| Payment handlers (`payments.register_payment_handler(purpose, …)`) | each paid module | Captured, refunded and failed callbacks route to the owning module |
| Link context validators (`affiliates.register_link_context_validator`) | posts and campaigns | Affiliates, which checks a link may be attached to its post or campaign |

Cross-module ids are real foreign keys. `app/services/references.py` checks them first, so a bad id returns a clear 4xx and ownership is enforced. For example, you can only attach your own outfit to a post or post into a community you belong to, and an ad can only promote the brand's own or sponsored post.

## Request lifecycle

1. `RequestContextMiddleware` assigns a request id, which is echoed in `X-Request-ID` and bound to structlog.
2. `deps.get_db` opens a session. The route's work is one transaction: it commits on success and rolls back on any error. Services only `flush()`.
3. Auth decodes the JWT. It checks the session id (`sid`) is still live and the token version (`tv`) matches, so logout-all and password changes revoke immediately. It then loads permissions from the DB-backed RBAC tables.
4. `require_permission("x:y")` gates the action type. Resource access (brand team, community role, owner) is checked in the service.
5. Errors are `AppError` subclasses rendered as `{"error": {"code", "message", "details"}}` with the right status. Unexpected errors return a generic 500 with the request id.
6. Background work is queued with `enqueue(task, ..., session=session)`, which sends after commit and drops the task on rollback.

Security counters (failed logins, OTP attempts, refresh-token reuse) are written in their own transaction. That way an error response can't roll them back.

## Money

Every amount is an integer number of paise, and rates are basis points. Every balance comes from the double-entry ledger (`ledger_accounts`, `ledger_transactions`, `ledger_entries`):
- Each transaction balances per currency and carries a unique idempotency key.
- Balances are never stored; they are always derived from entries.
- A trial balance of zero is asserted throughout the test suite.

```mermaid
flowchart LR
  pay[Razorpay capture] --> gc[gateway_clearing]
  gc --> esc[campaign / booking / ad escrow]
  gc --> rev[revenue:source]
  gc --> tax[tax_payable]
  esc --> ep["earnings_pending (creator / stylist)"]
  aff[affiliate_receivable] --> ep
  ep -->|"hold period over (earning-release:txn)"| ea[earnings_available]
  ea -->|payout request| pr[payout_reserved]
  pr -->|payout sent| pit[payouts_in_transit]
```

The flow, step by step:
1. **Checkout.** The module creates a `Payment` and a provider order.
2. **Confirmation.** The client confirms with the checkout signature, and the server also fetches the payment from the provider. Webhooks are signature-verified and deduplicated.
3. **Capture.** On capture the owning module's handler posts the ledger transaction: fund escrow, recognise revenue, or extend a subscription.
4. **Pending earnings.** Earnings land in `earnings_pending` with `meta.available_at`.
5. **Release.** An hourly task moves each matured credit to `earnings_available`.
6. **Clawbacks.** These go through `earnings.clawback_leg` and name the earning they reverse (`reverses_transaction_id`). Before release they debit pending and the release nets them out; after release they debit available. A reversal can therefore never release someone else's held money early.
7. **Payouts.** These need KYC, a verified phone, the minimum balance and a single open request. They reserve funds before any money moves.

Entitlements combine plan limits (JSONB on `subscription_plans`) with monthly `usage_counters` and purchasable AI credits. When none of them cover an action, the request fails with `402`.

## Background jobs

There are three Celery queues: `default`, `notifications` and `ai`. Beat schedules the jobs below. Every job is idempotent, uses row locks or `SKIP LOCKED` where it competes, and commits its own transaction.

| Every | Jobs |
|---|---|
| 1 min | Publish scheduled posts and outfits, advance challenges, close battles, planner reminders |
| 2 to 5 min | Expire booking holds, booking reminders |
| 15 min | Backfill invoices |
| hourly | Release matured earnings, approve affiliate commissions, subscription lifecycle (renew, dunning, downgrade), recognise ad spend, refresh creator metrics, auto-complete bookings |
| 6 h | Expire try-on results |
| daily | Process account deletions (after the grace period), aggregate platform metrics |

Event-driven tasks:
- Email, SMS and push delivery
- AI wardrobe classification
- Try-on jobs
- Visual-search indexing when posts or products change

## Realtime

`/ws` accepts a connection, then requires an `auth` frame carrying an access token within a few seconds. Over that connection it handles:
- direct and group messages, typing indicators and read receipts
- presence, stored in Redis with a TTL
- live notifications

Every API instance subscribes to `user:{id}:events` in Redis for each connected user, so any instance can deliver an event.

## AI

`app/ai` wraps every model behind a client with timeouts, a circuit breaker and fallbacks:

| Feature | Fallback when the model is unavailable |
|---|---|
| Stylist chat (Ollama) | Rule responder for occasion, colour and weather questions |
| Embeddings and visual search (FashionCLIP + Qdrant) | A 64-d colour and texture vector searched in Postgres |
| Classification and detection | Heuristics |
| Background removal and try-on | Return 503 / fail the job and refund its charge |

Other rules:
- AI calls are rate-limited and charged through entitlements: quota first, then credits.
- Every call is logged in `ai_requests`, and deterministic results are cached in Redis.
- Try-on needs explicit consent. Person photos go to the private prefix and are deleted when the job ends. Results are private unless the owner shares them.
- The stylist refuses to infer sensitive traits such as ethnicity, religion or weight.

## Security summary

- **Passwords and accounts:**
  - Passwords are hashed with Argon2id.
  - An account locks after `auth.max_failed_logins` failures within `auth.lockout_minutes`. Logins, OTPs, registration and password resets are also rate-limited per IP.
  - Suspicious-login alerts fire for new devices.
  - Optional OTP login is available by email or SMS.
- **Tokens:**
  - JWT access tokens are signed with HS256 and live 15 minutes by default.
  - Refresh tokens are opaque, HMAC-hashed at rest and rotated on every use. Reusing an old refresh token revokes the whole session.
- **Authorisation:**
  - RBAC lives in the database.
  - Tenancy checks cover brand teams and agencies that manage client brands.
  - Every privileged action is written to `audit_logs`.
- **Data protection:**
  - Sensitive fields (payout account details, KYC references) are encrypted with Fernet using `FIELD_ENCRYPTION_KEY`.
  - Uploads are re-encoded and stripped of EXIF metadata.
  - Private files (verification documents, try-on images) live in a separate private bucket or directory that is never served publicly.
- **Abuse controls:**
  - Rate limits are Redis-based and apply per user and per IP.
  - Text moderation hooks run on user content, and reports and auto-hide thresholds feed a moderation queue.
  - Votes from accounts that are too new or unverified are recorded but not counted.
- **Privacy:** GDPR-style data export and account erasure, with a grace period.
- **Configuration:** production settings are validated at startup. The app refuses to boot with weak secrets, `DEBUG`, the fake payment provider, local storage, or a missing private bucket or encryption key.
