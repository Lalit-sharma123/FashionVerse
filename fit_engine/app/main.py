"""FashionVerse fit-engine: size prediction, fit-model training and brand sizing insights (see API.md)."""
from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import db
from .config import settings
from .engine import service
from .engine.ml import store as model_store
from .insights import BrandNotFound, brand_insights
from .ml import jobs, registry, scheduler
from .monitoring import monitoring
from .schemas import PredictIn, PredictOut, TrainIn

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("fit_engine")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # With Celery, periodic retraining is scheduled by celery beat and runs in the worker, not here.
    if settings.task_backend == "thread":
        scheduler.start()
    try:
        yield
    finally:
        scheduler.stop()
        db.close_pool()


if not settings.token:
    import logging
    logging.getLogger("fit_engine").warning(
        "FIT_ENGINE_TOKEN is not set: /v1/ endpoints accept requests without a token. "
        "Set it (and the same value for the web app) before exposing this service beyond a private network."
    )

app = FastAPI(title="FashionVerse fit-engine", version="1.0.0", lifespan=lifespan)


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message})


@app.middleware("http")
async def token_check(request: Request, call_next):
    if settings.token and request.url.path.startswith("/v1/"):
        given = request.headers.get("x-fit-token", "")
        if not hmac.compare_digest(given.encode(), settings.token.encode()):
            return error(401, "Invalid or missing fit-engine token.")
    return await call_next(request)


@app.exception_handler(StarletteHTTPException)
async def http_error(_request: Request, exc: StarletteHTTPException):
    return error(exc.status_code, str(exc.detail) if exc.detail else "Request failed.")


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return error(400, f"Invalid request: {where} {first.get('msg', '')}".strip())


@app.exception_handler(Exception)
async def unexpected_error(_request: Request, exc: Exception):
    log.exception("unhandled error: %s", exc)
    return error(500, "Internal error in the fit engine.")


# ---- endpoints -------------------------------------------------------------------------------------------------

@app.get("/health")
def health():
    ok = db.ping()
    return {"status": "ok", "db": ok, "activeModel": model_store.active_version() if ok else None,
            "engines": ["rules", "ml"], "device": "cpu", "taskBackend": settings.task_backend,
            "trainThreads": settings.train_threads, "predictThreads": settings.predict_threads}


@app.post("/v1/predict", response_model=PredictOut)
async def predict(body: PredictIn):
    override = body.body.model_dump(exclude_none=True) if body.body else None
    try:
        return await run_in_threadpool(service.predict, body.productId, body.userId, override, body.log)
    except service.NotFound as exc:
        return error(404, str(exc))


@app.get("/v1/brands/{brand_id}/insights")
async def insights(brand_id: int, days: int = Query(90, ge=1, le=730)):
    try:
        return await run_in_threadpool(brand_insights, brand_id, days)
    except BrandNotFound as exc:
        return error(404, str(exc))


@app.get("/v1/monitoring")
async def get_monitoring(days: int = Query(30, ge=1, le=365)):
    return await run_in_threadpool(monitoring, days)


@app.get("/v1/models")
async def models():
    from .ml.dataset import readiness

    def load():
        active = registry.active()
        return {"models": registry.list_models(), "active": active["version"] if active else None,
                "training": jobs.status(), "readiness": readiness()}

    return await run_in_threadpool(load)


@app.post("/v1/models/train")
async def train_model(body: TrainIn | None = None):
    from .ml.dataset import readiness

    body = body or TrainIn()
    if await run_in_threadpool(jobs.active_run):
        return error(409, "A training run is already queued or in progress.")
    if body.source == "production" and not body.force:
        r = await run_in_threadpool(readiness)
        if r["labelledSamples"] < settings.min_train_samples:
            return JSONResponse(status_code=200, content={
                "started": False,
                "reason": f"Only {r['labelledSamples']} labelled samples; need {settings.min_train_samples}.",
            })
    try:
        queued = await run_in_threadpool(jobs.enqueue, body.source, body.samples, "manual")
    except jobs.AlreadyRunning as exc:
        return error(409, str(exc))
    except jobs.QueueUnavailable as exc:
        return error(503, str(exc))
    return JSONResponse(status_code=202, content=queued)


@app.post("/v1/models/deactivate")
async def deactivate():
    previous = await run_in_threadpool(registry.deactivate)
    return {"active": None, "deactivated": previous}


@app.post("/v1/models/{version}/activate")
async def activate(version: str):
    try:
        return await run_in_threadpool(registry.activate, version)
    except registry.RegistryError as exc:
        return error(exc.status, str(exc))
