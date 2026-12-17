# FashionVerse fit-engine

Python FastAPI service behind **Advanced Fit & Size Intelligence**. For every product it predicts how each size
will fit a shopper (tight / perfect / loose overall, tight / regular / loose per body area), recommends a size with a
confidence and plain-language explanation, trains and serves LightGBM / XGBoost fit models, monitors predictions, and
computes brand sizing insights (size-related returns, fit problems per product and area).

It is internal: the Express web app calls it (`FIT_ENGINE_URL`, header `X-Fit-Token`) and handles auth, validation and
all writes of profiles, charts, feedback and purchases. Both share the `fashionverse_web` PostgreSQL database; the
schema belongs to the web app (Drizzle, `src/db/schema.ts`). The engine never creates or alters tables; it only
writes `fit_predictions` and `fit_model_versions`. The HTTP contract is in [API.md](API.md).

```
app/
  main.py            FastAPI app, token check, {"error": "..."} errors
  config.py, db.py   settings (env) and psycopg 3 connection pool
  schemas.py         request / response models
  engine/
    measurements.py  areas, standard chart, garment typing, size order (ported from src/services/fitService.ts)
    base.py          FitContext + Predictor protocol
    rules.py         measurement engine (documented constants: design ease, preference, tolerance, stretch)
    ml.py            serves the active model from the registry (falls back to rules when it can't)
    service.py       builds the /v1/predict response, explanations, confidence, logging
  ml/
    dataset.py       labelled rows from fit_feedback + size-related returns in fit_purchases
    features.py      cleaning, feature engineering, encoding (FeaturePipeline is saved with the model)
    synthetic.py     in-memory synthetic data for demos and tests (never written to the database)
    train.py         training, evaluation, promotion gate, CLI
    registry.py      fit_model_versions: versions, activation
    jobs.py          training jobs: queue (Celery or thread), execute, status in fit_training_runs
    runner.py        one training run at a time (Postgres advisory lock)
    scheduler.py     periodic retraining for the thread backend (Celery uses beat instead)
  celery_app.py      Celery app: fit.train and fit.retrain_check tasks, beat schedule
  insights.py        GET /v1/brands/{id}/insights
  monitoring.py      GET /v1/monitoring
tests/               pytest (rules, features, training, API)
```

## How a size is predicted

1. **Inputs**: the shopper's profile (`fit_profiles`) merged with any `body` sent in the request, the product's size
   chart (brand chart per size, standard chart for sizes the brand left out), its fit spec (chart type body/garment,
   fabric stretch, fit type), review fit votes and verified fit feedback.
2. **Per body area** (`rules.py`): room = garment - body. For a *body* chart the row is the body the size is cut for, so
   the deviation from the designed fit is `chart - body`; for a *garment* chart it is `chart - body - design ease`
   (by area and fit type). The shopper's fit preference moves the target, fabric stretch widens the tight side, and
   reviews / verified feedback add a small bias (for example a strong "runs small" makes every size behave ~2.5 cm smaller).
   Each area is tight / regular / loose with soft probabilities.
3. **Per size**: a size that is tight in any fit-critical area (chest, waist, hip, shoulder) is not "perfect";
   sleeve and inseam ("may be short") are shown per area but weigh little on the overall label. Probabilities sum to 1.
4. **Engine**: when an active ML model exists and the shopper has the garment's primary measurement (chest for tops,
   waist for bottoms, any of chest/waist/hip for dresses), the model gives the per-size probabilities
   (`engine.type = "ml"`); otherwise the rules engine does. Per-area details are always measurement-based.
5. **Recommendation**: the available size with the best `P(perfect) + 0.35 x P(loose)` (sizing up beats sizing down
   when nothing fits well). **Confidence** combines that probability, how many relevant measurements were available,
   brand vs standard chart, and the margin to the runner-up.
6. Products that aren't sized (bags, jewellery, shoes) return `applicable: false`; one-size apparel ("Free Size")
   gets that size with low confidence and an honest explanation; with no measurements the engine uses the usual size
   (lower confidence) or asks for a profile (`needsProfile: true`).

## Running locally

```bash
cd fit_engine
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
#   (or: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt)
export DATABASE_URL=postgres://fashionverse:fashionverse@localhost:55432/fashionverse_web
export FIT_ENGINE_TOKEN=dev-token          # optional; the web app must send the same value
.venv/bin/uvicorn app.main:app --port 8200 --reload

curl localhost:8200/health
curl -X POST localhost:8200/v1/predict -H 'X-Fit-Token: dev-token' -H 'content-type: application/json' \
     -d '{"productId": 29, "body": {"chestCm": 96, "shoulderCm": 45, "fitPreference": "regular"}, "log": false}'
```

Training jobs go to a Celery worker through Redis by default. For local development without Redis, run training in an
in-process background thread instead:

```bash
export FIT_TASK_BACKEND=thread
```

or start Redis and a worker (and beat, for periodic retraining):

```bash
docker run -d --name fit-redis -p 127.0.0.1:6379:6379 redis:7-alpine
export FIT_CELERY_BROKER_URL=redis://localhost:6379/5
.venv/bin/celery -A app.celery_app worker -Q fit_training --concurrency 1 --loglevel INFO
.venv/bin/celery -A app.celery_app beat --loglevel INFO --schedule /tmp/fit-celerybeat-schedule
```

Point the web app at it with `FIT_ENGINE_URL=http://localhost:8200` and the same `FIT_ENGINE_TOKEN` in the root `.env`.

Tests (DB-backed tests use `DATABASE_URL`, default the local dev database on port 55432, create rows marked
`fitenginetest_*` / `FIT-ENGINE-TEST` and delete them; they are skipped when the database is unreachable):

```bash
.venv/bin/python -m pytest -q
```

## Docker

`docker compose up -d --build` starts three containers from one image, all CPU-only:

| Service | Command | Role | Limits (env) |
|---|---|---|---|
| `fit-engine` | uvicorn | predictions, insights, monitoring, queues training jobs | `FIT_ENGINE_MEMORY` (1g) |
| `fit-worker` | `celery worker -Q fit_training --concurrency 1` | trains models; one job at a time, each in a fresh process | `FIT_WORKER_CPUS` (4), `FIT_WORKER_MEMORY` (2g) |
| `fit-beat` | `celery beat` | schedules the periodic retraining check | 256m |

They use the stack's Redis (database 5) as the queue, internal port 8200 (not published) and the `fit_models` volume
at `/models` for trained models. The `web` service gets `FIT_ENGINE_URL=http://fit-engine:8200`.
Set `FIT_ENGINE_TOKEN` in the root `.env` to protect it. Standalone:

```bash
docker build -t fashionverse-fit-engine fit_engine
docker run -p 8200:8200 -v fit-models:/models -e DATABASE_URL=postgres://... -e FIT_ENGINE_TOKEN=change-me fashionverse-fit-engine
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgres://fashionverse:fashionverse@localhost:5432/fashionverse_web` | The web app's database |
| `FIT_ENGINE_TOKEN` | – | When set, every `/v1/*` call needs header `X-Fit-Token` (web app: same variable) |
| `FIT_MODEL_DIR` | `fit_engine/models` (Docker: `/models`) | Where model artifacts (`.joblib`) are written and read |
| `FIT_DB_POOL_MAX` | `5` | Connection pool size |
| `FIT_ALGORITHM` | `lightgbm` | `lightgbm` or `xgboost`; falls back to the other if one isn't installed |
| `FIT_MIN_TRAIN_SAMPLES` | `300` | Labelled samples needed for automatic activation (and for scheduled retraining) |
| `FIT_MIN_CLASS_SAMPLES` | `20` | Samples needed per class (tight / perfect / loose) for automatic activation |
| `FIT_MIN_F1` | `0.6` | Minimum macro F1 on the test set; below it the model is rejected |
| `FIT_TRAIN_INCLUDE_UNVERIFIED` | `false` | Also train on fit feedback not linked to a brand-confirmed purchase |
| `FIT_ALLOW_SYNTHETIC_ACTIVATION` | `false` | Allow activating models trained on synthetic data (demos only) |
| `FIT_TASK_BACKEND` | `celery` | `celery`: training runs as Celery jobs in `fit-worker`; `thread`: in-process background thread (development, tests) |
| `FIT_CELERY_BROKER_URL` | `redis://localhost:6379/5` | Celery broker (Docker: `redis://redis:6379/5`) |
| `FIT_TRAIN_THREADS` | `4` | CPU threads for one training run (4–8 recommended); capped at the CPUs available |
| `FIT_PREDICT_THREADS` | `1` | CPU threads per prediction request |
| `FIT_MAX_TRAIN_ROWS` | `200000` | Most recent labelled rows used per run (bounds memory) |
| `FIT_TRAIN_TIME_LIMIT` | `3600` | Seconds before a training job is stopped; stuck runs are marked failed after twice this |
| `FIT_RETRAIN_ENABLED` | `true` | Periodic retraining in the background |
| `FIT_RETRAIN_INTERVAL_HOURS` | `24` | How often to check whether to retrain |
| `FIT_RETRAIN_MIN_NEW` | `50` | New validated samples since the last production model needed to retrain |
| `FIT_MODEL_REFRESH_SECONDS` | `15` | How often a worker re-reads which model is active |
| `FIT_LOW_CONFIDENCE` | `0.5` | Threshold for `lowConfidenceShare` in monitoring |

## Training, promotion and retraining

**Data** (`ml/dataset.py`): verified `fit_feedback` rows (the overall fit reported for the size worn, with the body
snapshot taken at the time) plus `fit_purchases` returned or exchanged as `too_small` (label tight) or `too_large`
(label loose). A feedback row linked to a purchase wins over the purchase; rows are de-duplicated per
(user, product, size). Each row is joined with the product's size-chart row for that size, its fit spec and category.

**Pipeline** (`ml/features.py`, `ml/train.py`): cleaning (plausible body ranges, values a little outside are clipped,
impossible ones become missing; rows without any area that has both a body and a chart value are dropped) ->
features (per area: body, chart, estimated garment, room, deviation from the designed fit, room ratio, missing flag;
tightest / loosest / mean deviation, height, weight, BMI, size rank and position, stretch, fit type, preference, chart
type and source, garment type, one-hot category with an "other" bucket) -> stratified 80/20 split -> class-weighted
LightGBM (or XGBoost) multiclass model -> accuracy, macro precision / recall / F1, per-class metrics, confusion matrix,
log loss, and the **rules engine's accuracy and F1 on the same test set** as a baseline. The fitted feature pipeline is
saved inside the artifact so inference uses the identical transform; training means of body measurements are stored
in `feature_schema` for drift monitoring.

**Versions**: `YYYY.MM.DD-N`, artifact `FIT_MODEL_DIR/fit-<version>-<algorithm>.joblib`, a row in `fit_model_versions`.

**Promotion gate**: a new model is activated automatically only when the data source is production, there are at
least `FIT_MIN_TRAIN_SAMPLES` samples and `FIT_MIN_CLASS_SAMPLES` per class, macro F1 >= `FIT_MIN_F1`, it beats the
rules baseline, and it is not worse than the active model. Failing the quality bar (F1 floor or rules baseline) ->
`rejected`; anything else -> `candidate` (can be activated by an admin with `POST /v1/models/{version}/activate`).
`POST /v1/models/deactivate` returns to rules-only. Until a model is active, every prediction uses the rules engine.

**Training jobs**: `POST /v1/models/train` (admin "Train now") only records a row in `fit_training_runs` and queues
a Celery task; it answers 202 with the `runId` right away, 409 while another run is queued or running, and 503 when
Redis is unreachable. The worker runs it, then stores the status, message, model version, duration, peak memory and
thread count on that row. `GET /v1/models` → `training` reads that table, so every API worker reports the same status.

**CPU and memory**: no GPU is used anywhere and nothing processes images. LightGBM (`device_type=cpu`) and XGBoost
(`tree_method=hist`, `device=cpu`) train with `FIT_TRAIN_THREADS`; predictions use `FIT_PREDICT_THREADS` per request,
because each request scores only a few sizes. Feature matrices are float32, the training matrix is freed before
evaluation, at most `FIT_MAX_TRAIN_ROWS` rows are used, and each Celery job runs in a fresh child process
(`worker_max_tasks_per_child=1`) so its memory returns to the system. On a 4-core machine a 20,000-row synthetic run
takes about 6 s and peaks around 260 MB. Models are saved with joblib (`.joblib`, model plus its feature pipeline).

**Retraining**: every `FIT_RETRAIN_INTERVAL_HOURS` the scheduler (celery beat → `fit.retrain_check` in the worker) trains when there are enough samples overall and at
least `FIT_RETRAIN_MIN_NEW` new ones since the last production model; the gate decides whether it goes live. A Postgres
advisory lock makes sure only one worker / container trains at a time (`POST /v1/models/train` answers 409 meanwhile).

**Monitoring** (`GET /v1/monitoring`): predictions per engine, average confidence, share below `FIT_LOW_CONFIDENCE`,
realised accuracy (the fit predicted for the size a shopper later reported vs what they reported), drift of body
measurements vs the active model's training data (shift in standard deviations), daily counts.

### Demo with synthetic data

There is no production fit data on a fresh install, so the ML path can be demonstrated with synthetic data. It is
generated in memory (bodies, brand charts with vanity sizing, stretch, fit types, labels from a hidden ground truth
with noise) and **never written to `fit_feedback` / `fit_purchases`**:

```bash
.venv/bin/python -m app.ml.train --source synthetic --samples 4000                     # registered as a candidate
FIT_ALLOW_SYNTHETIC_ACTIVATION=true .venv/bin/python -m app.ml.train --source synthetic --activate
# or through the API: POST /v1/models/train {"source": "synthetic", "samples": 4000}
```

To activate a synthetic model the running engine also needs `FIT_ALLOW_SYNTHETIC_ACTIVATION=true`. Deactivate it
(`POST /v1/models/deactivate`) before real shoppers use the site. Production training is the same command with
`--source production` (the default).
