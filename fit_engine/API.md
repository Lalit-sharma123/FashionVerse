# Fit engine: API contract

The **fit-engine** is a Python FastAPI service that predicts how each size of a product will fit a shopper,
trains and serves LightGBM/XGBoost fit models, and computes brand sizing insights. It shares the web app's
PostgreSQL database (`fashionverse_web`). The tables are defined in `src/db/schema.ts` (Drizzle) and created by
`npm run db:push` / the `web-db-push` container. The engine never creates or alters tables.

```
Browser ──> Express web app (auth, validation, writes) ──X-Fit-Token──> fit-engine (predict, train, insights)
                    │                                                         │
                    └──────────────── PostgreSQL fashionverse_web ────────────┘
```

The engine is internal: it is not published to the internet and trusts the `userId` that Express sends.
When `FIT_ENGINE_TOKEN` is set, every `/v1/*` call must carry header `X-Fit-Token: <token>`; otherwise 401.
If the engine is down, Express answers 503 for the new endpoints, and the existing Fit Score card keeps working.

## Data the engine reads

| Table | Columns used |
|---|---|
| `products` | id, brand_id, name, category, sizes (jsonb string[]), in_stock |
| `brands` | id, name |
| `fit_profiles` | user_id, height_cm, weight_kg, chest_cm, waist_cm, hip_cm, shoulder_cm, inseam_cm, sleeve_cm, usual_top_size, usual_bottom_size, fit_preference (slim/regular/relaxed) |
| `product_size_charts` | product_id, chart jsonb `{ "<size>": { chest?, waist?, hip?, shoulder?, sleeve?, inseam?, length? } }` (cm) |
| `product_fit_specs` | product_id, chart_type (body/garment), fabric_stretch (none/low/medium/high), fit_type (slim/regular/relaxed/oversized), fabric |
| `product_reviews` | product_id, fit_feedback (runs_small/true_to_size/runs_large), size_purchased |
| `fit_feedback` | user_id, product_id, purchase_id, size_worn, overall (tight/perfect/loose), areas jsonb, returned, return_reason, verified, body_snapshot jsonb, created_at |
| `fit_purchases` | ref, user_id, product_id, brand_id, size, status (clicked/purchased/returned/exchanged/cancelled), return_reason, body_snapshot, confirmed_at, created_at |

Writes: `fit_predictions` (one row per `/v1/predict`), `fit_model_versions` (registry), `fit_training_runs` (training jobs).

`body_snapshot` has the same keys as the profile, camelCase:
`{ heightCm, weightKg, chestCm, waistCm, hipCm, shoulderCm, inseamCm, sleeveCm, fitPreference, usualTopSize, usualBottomSize }`.

## Vocabulary

- Body areas: `chest, waist, hip, shoulder, sleeve, inseam, length`.
- Overall fit of a size (the ML class): `tight | perfect | loose`.
- Per-area fit shown to shoppers: `tight | regular | loose`.
- Garment types (same rules as `garmentTypeFor` in `src/services/fitService.ts`): `top | dress | bottom | none`.
  Areas checked: top = chest, shoulder, sleeve, length; dress = chest, waist, hip, shoulder, length;
  bottom = waist, hip, inseam; none = not sized (bags, shoes, jewellery).
- Return reasons: `too_small, too_large, fit_issue, quality, not_as_described, changed_mind, other`.
  Training labels: `too_small` → tight, `too_large` → loose. Other reasons are not fit labels.

## Endpoints

### `GET /health`
`{ "status": "ok", "db": true, "activeModel": "2026.12.17-1" | null, "engines": ["rules","ml"] }`. No token needed.

### `POST /v1/predict`
Request (`userId` and `body` both optional; `body` overrides stored profile fields, used for "what if" and for signed-out shoppers):
```json
{ "productId": 12, "userId": 7, "body": { "chestCm": 92, "fitPreference": "regular" }, "log": true }
```
Response 200 (404 `{ "error": "Product not found." }` when the product does not exist):
```json
{
  "productId": 12,
  "predictionId": 345,
  "garmentType": "top",
  "applicable": true,
  "hasProfile": true,
  "needsProfile": false,
  "missingMeasurements": ["shoulder"],
  "recommendedSize": "M",
  "confidence": 0.82,
  "engine": { "type": "rules", "modelVersion": null, "label": "Measurement-based" },
  "chart": { "source": "brand", "type": "body" },
  "fabric": { "stretch": "medium", "fitType": "regular", "fabric": "Cotton with 4% elastane" },
  "sizes": [
    {
      "size": "M",
      "available": true,
      "fit": "perfect",
      "probabilities": { "tight": 0.08, "perfect": 0.81, "loose": 0.11 },
      "areas": [
        { "area": "chest", "fit": "regular", "bodyCm": 92, "garmentCm": 100, "easeCm": 8.0, "note": "8 cm of room, a regular fit" },
        { "area": "shoulder", "fit": "tight", "bodyCm": 46, "garmentCm": 44, "easeCm": -2.0, "note": "May feel snug across the shoulders" }
      ]
    }
  ],
  "explanation": [
    "Size M fits your chest (92 cm) with 8 cm of room, which matches your regular fit preference.",
    "The fabric has medium stretch, so a snug shoulder will give a little.",
    "4 of 6 reviewers say this runs small, so we moved one step up."
  ],
  "reviewSignal": { "total": 6, "runsSmall": 4, "trueToSize": 2, "runsLarge": 0, "verdict": "runs_small" },
  "feedbackSignal": { "verified": 3, "tight": 2, "perfect": 1, "loose": 0 }
}
```
Rules:
- `sizes` lists every size in `products.sizes`, smallest first; `available` is false only for sizes the product does not stock.
- When `applicable` is false (garmentType `none`), `sizes` is `[]`, `recommendedSize` is null and `explanation` says why.
- When there is no profile and no `body`, `needsProfile` is true, `recommendedSize` may come from usual size or be null.
- `confidence` is 0..1. `engine.type` is `ml` only when an active model exists and every feature it needs is present; otherwise `rules`.
- `predictionId` is null when `log` is false.

### `GET /v1/brands/{brandId}/insights?days=90`
```json
{
  "brandId": 1, "days": 90,
  "summary": { "orders": 120, "returns": 18, "sizeReturns": 11, "sizeReturnRate": 0.092, "feedbackCount": 64, "verifiedFeedback": 40, "perfectFitRate": 0.62, "predictionsServed": 900 },
  "products": [
    {
      "productId": 4, "name": "Slate Relaxed Linen Blazer", "category": "Jackets",
      "orders": 30, "returns": 6, "sizeReturns": 5, "sizeReturnRate": 0.167,
      "returnReasons": { "too_small": 4, "too_large": 1 },
      "feedback": { "total": 20, "tight": 9, "perfect": 9, "loose": 2 },
      "problemAreas": [ { "area": "shoulder", "tight": 7, "loose": 0, "total": 15 } ],
      "sizes": [ { "size": "M", "orders": 12, "returns": 3, "tight": 5, "perfect": 4, "loose": 0 } ],
      "verdict": "runs_small",
      "insight": "Runs small at the shoulder: 7 of 15 shoppers found it tight. Consider adding 2 cm to shoulder width or advising one size up.",
      "hasSizeChart": true, "hasFitSpec": true
    }
  ],
  "insights": ["3 products have no size chart; shoppers get standard-chart predictions for them."]
}
```

### Model registry and training
- `GET /v1/models` → `{ "models": [ModelVersion], "active": "2026.12.17-1" | null, "training": { "running": false, "lastRunAt": "...", "lastResult": "..." }, "readiness": { "labelledSamples": 40, "minSamples": 300, "newSinceLastTraining": 12 } }`
- `POST /v1/models/train` body `{ "force": false, "source": "production" | "synthetic" }` → 202 `{ "started": true, "runId": 12, "backend": "celery" }` (the job is queued for the Celery worker), 409 when a run is already queued or in progress, 503 when the queue (Redis) is unavailable, or 200 `{ "started": false, "reason": "Only 40 labelled samples; need 300." }`.
- `training` in `GET /v1/models` also has `queued`, `backend` (celery/thread), `trainThreads`, `currentRun` and `recentRuns` (rows of `fit_training_runs`: id, taskId, source, trigger, status queued/running/succeeded/failed/skipped, version, message, trainThreads, durationMs, peakMemoryMb, createdAt, startedAt, finishedAt).
- `POST /v1/models/{version}/activate` → the version (404 unknown, 409 if rejected or synthetic without `FIT_ALLOW_SYNTHETIC_ACTIVATION=true`).
- `POST /v1/models/deactivate` → back to rules-only.

`ModelVersion`:
```json
{ "version": "2026.12.17-1", "algorithm": "lightgbm", "status": "active", "dataSource": "production",
  "trainSamples": 800, "testSamples": 200, "trainedAt": "...", "activatedAt": "...", "notes": "",
  "metrics": { "accuracy": 0.81, "precisionMacro": 0.79, "recallMacro": 0.78, "f1Macro": 0.78,
               "perClass": { "tight": { "precision": 0.8, "recall": 0.75, "f1": 0.77, "support": 60 }, "perfect": {...}, "loose": {...} },
               "confusionMatrix": { "labels": ["tight","perfect","loose"], "matrix": [[45,10,5],[8,90,7],[3,9,23]] },
               "baselineRulesAccuracy": 0.66 } }
```

### `GET /v1/monitoring?days=30`
```json
{ "days": 30, "predictions": 900, "byEngine": { "rules": 700, "ml": 200 }, "avgConfidence": 0.71,
  "lowConfidenceShare": 0.12,
  "realisedAccuracy": { "rules": { "n": 40, "accuracy": 0.65 }, "ml": { "n": 15, "accuracy": 0.8 } },
  "drift": { "chestCm": { "trainMean": 94.1, "recentMean": 96.0, "shift": 0.21 } },
  "daily": [ { "date": "2026-12-01", "predictions": 30, "avgConfidence": 0.7 } ] }
```
`realisedAccuracy` compares the overall fit predicted for the size a shopper later reported (`fit_feedback`) with what they reported.

## Implementation notes and additions (fit-engine v1)

Additive only; nothing above was removed or renamed.

- Errors: every non-2xx is `{ "error": "..." }`; invalid JSON / fields → 400; unknown brand → 404 `{ "error": "Brand not found." }`.
- `/v1/predict`:
  - `basis`: `measurements | usual_size | one_size | none` (what the answer rests on).
  - `fabric.specified`: false when the product has no `product_fit_specs` row (defaults low stretch / regular fit are used).
  - Per area: `chartCm` is the value as listed in the chart; `garmentCm` is the estimated garment measurement
    (for a body chart: chart + the designed ease of the fit type); `easeCm` = garmentCm − bodyCm (room).
    `length` and areas the shopper hasn't measured are not scored.
  - Sizes without chart data (or when there are no measurements) have `fit: null`, `probabilities: null`, `areas: []`.
  - With `basis = usual_size` the per-size probabilities come from the standard body of that size and `areas` is empty.
  - One-size apparel (e.g. "Free Size" saree): `applicable: true`, that size recommended with confidence 0.4.
  - Products whose sizes are in no chart (e.g. footwear "UK 6") → `applicable: false`, `sizes: []`, even if the ported
    `garmentTypeFor` says `top` (it maps category "Footwear" to `top` via the word "wear" unless the name says
    sneaker/shoe/boot; the engine mirrors that on purpose).
  - `available` is `products.in_stock` (every listed size is stocked).
- `/v1/brands/{id}/insights`: adds `brandName`. `verdict` is `runs_small | runs_large | true_to_size | mixed | not_enough_data`
  (tight feedback + `too_small` returns vs loose + `too_large`, at least 3 reports). Orders = fit_purchases with status
  purchased / returned / exchanged; size returns = returned or exchanged with reason too_small / too_large / fit_issue.
  `products` lists sized products plus any product with orders or feedback, most problems first.
- `/v1/monitoring`: adds `lowConfidenceThreshold`, `activeModel`, and `n` per drift entry; `accuracy` is null when `n` is 0.
  Drift is only computed against an active model (empty otherwise).
- `/v1/models`: `readiness.byClass`; `POST /v1/models/train` also accepts `samples` (synthetic row count, 200..200000);
  `POST /v1/models/deactivate` → `{ "active": null, "deactivated": "<version>" | null }`.
  Extra metrics: `f1Weighted`, `logLoss`, `meanConfidence`, `baselineRulesF1Macro`, `classDistribution`, `droppedRows`,
  `trainSeconds`, `topFeatures`. Model status values: `candidate | active | retired | rejected`.
