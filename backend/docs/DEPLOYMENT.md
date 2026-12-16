# Deployment guide

## Topology

The repository's `docker-compose.yml` is a complete single-host deployment: the web app (`web`, port 3000), nginx in front of the API (port 8000), api, worker, beat, PostgreSQL, Redis and Qdrant, plus an optional `ai` profile with ai-service and ollama. It suits staging and small production setups.

At larger scale, run the same images on any orchestrator. Each component below scales or is provisioned as follows:

| Component | How to run it |
|---|---|
| api | N replicas behind a load balancer. Stateless; WebSockets need the LB to allow upgrades (nginx config included). |
| worker | Scale per queue: `-Q default`, `-Q notifications`, `-Q ai` (CPU/GPU-heavy, keep separate). |
| beat | **Exactly one** instance. |
| PostgreSQL 16 | Managed service recommended (PITR backups, a read replica later for analytics). |
| Redis 7 | Managed, persistence on, `maxmemory-policy noeviction`. Redis is also the Celery broker and holds rate limits; eviction would drop tasks. |
| Object storage | Two S3-compatible buckets: **public** (media, served via CDN) and **private** (verification documents and try-on images; no public access, no CDN). |
| ai-service | Optional, GPU recommended. Reachable only from api and worker; protect with `AI_SERVICE_TOKEN`. |

## Configuration

Every setting comes from environment variables; see `backend/.env.example` for the full list with comments. With `APP_ENV=staging` or `production` the app **refuses to start** unless:
- `SECRET_KEY` and `JWT_SECRET_KEY` are random values of at least 32 characters. Generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- `FIELD_ENCRYPTION_KEY` is set. Generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. **Back this key up.** Losing it makes the encrypted payout details unreadable.
- `PAYMENT_PROVIDER=razorpay` with `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` and `RAZORPAY_WEBHOOK_SECRET`.
- `STORAGE_PROVIDER=s3` with `STORAGE_PRIVATE_BUCKET` set to a different bucket from `STORAGE_BUCKET`.
- `DEBUG=false`.

Also set:
- `CORS_ORIGINS`: the exact web origins.
- `PUBLIC_BASE_URL` / media CDN URL, as named in `.env.example`.
- `SMTP_*` and `SMS_*`.
- `EXPO_PUSH_ACCESS_TOKEN`, if you use push notifications.
- `BOOTSTRAP_ADMIN_EMAIL`: the first admin.

Keep secrets in your platform's secret store, never in the image or the repository. The `.dockerignore` excludes `.env`.

## First deployment

```bash
docker compose build
docker compose up -d                     # migrate and web-db-push run first, then the apps start
curl -fsS http://localhost:8000/health/ready   # checks database + redis
```

On startup the API seeds or refreshes the following. Every step is idempotent:
- roles and permissions
- default platform settings
- subscription plans
- wardrobe categories
- badges

To create the first admin, register with `BOOTSTRAP_ADMIN_EMAIL` and verify the email. Admins can then grant roles from the admin API.

**Razorpay:** point the dashboard webhook at `https://<api-host>/api/v1/payments/webhook` with the same secret as `RAZORPAY_WEBHOOK_SECRET`, and subscribe to these events:
- `payment.captured`
- `order.paid`
- `payment.failed`
- `refund.processed`
- `refund.failed`

Webhooks are signature-checked and deduplicated, so retries are safe. A `refund.failed` event marks the refund `failed` and logs `refund_failed_at_provider` at error level. Alert on that log line: the customer has not been repaid, and finance must retry or settle the refund manually.

## Releases and migrations

1. Build and push the image, tagged with the git SHA.
2. Run `alembic upgrade head` as a one-off job **before** rolling out new api and worker pods.
3. Roll the api and workers. Restart beat last.

Write migrations to be backward compatible (expand, then contract) so old and new pods can run side by side during a rollout. To add a non-null column: add it as nullable, backfill, then make it non-null in a later release. CI runs `alembic check`, which fails when models and migrations differ.

Rollback: redeploy the previous image. Only run `alembic downgrade` for a migration that is known to be reversible and hasn't yet written data you need.

## TLS, proxies and headers

- Terminate TLS at nginx or the load balancer. Enable HSTS and redirect HTTP to HTTPS.
- uvicorn runs with `--proxy-headers`, so the client IP comes from `X-Forwarded-For`. Rate limits and login records depend on that IP, so restrict `--forwarded-allow-ips` to your proxy's address range in production.
- nginx config:
  - Uploads are capped at 210 MB.
  - Auth routes have a tighter request limit.
  - `/ws` is proxied with upgrade headers.
  - `/media/` is served read-only from the public volume. Private files are never mounted into nginx.

## Operations

- **Health:**
  - `/health/live` checks only that the process is up.
  - `/health/ready` checks the database and Redis; use it for load-balancer readiness.
  - The worker healthcheck uses `celery inspect ping`.
- **Logs** are JSON (structlog) on stdout and carry `request_id`. Ship them to your log stack and alert on `level=error`.
- **Backups:**
  - PostgreSQL: daily snapshots plus WAL/PITR; test restores.
  - Private bucket: enable versioning.
  - Redis: optional, since it only holds rebuildable state and in-flight tasks.
- **Money checks:** `ledger.trial_balance()` must be `{currency: 0}`. Run it daily, for example from an admin shell or a scheduled job, and alert if it isn't. The admin finance endpoints show escrow and creator liabilities for reconciliation against Razorpay settlements.
- **Scheduled jobs:** if beat is down, scheduled posts, earnings releases, renewals and reminders stop. Monitor beat's liveness.

## Go-live checklist

- [ ] All production settings above are set, and the app boots with `APP_ENV=production`.
- [ ] `alembic upgrade head` has been applied, and `alembic check` is clean in CI.
- [ ] TLS and HSTS are on, `CORS_ORIGINS` is exact, and `--forwarded-allow-ips` is restricted.
- [ ] The private bucket blocks public access, and the public bucket is behind the CDN.
- [ ] The Razorpay webhook is configured and a test payment completes end to end, including the refund.
- [ ] SMTP and SMS are delivering: verify email, OTP and password reset.
- [ ] There is exactly one beat instance, and the workers consume all three queues.
- [ ] Backups are scheduled and a restore has been rehearsed.
- [ ] `FIELD_ENCRYPTION_KEY` is backed up separately from the database backups.
- [ ] A bootstrap admin exists, and `BOOTSTRAP_ADMIN_EMAIL` is cleared afterwards if you prefer.
- [ ] Alerting is set up for 5xx rate, worker queue depth, beat liveness and a nonzero trial balance.
- [ ] Licences for the optional AI models have been reviewed (see `ai_service/README.md`). Several are non-commercial.
