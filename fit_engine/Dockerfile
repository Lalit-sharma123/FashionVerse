# FashionVerse fit-engine: size prediction, fit-model training and brand sizing insights.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    FIT_MODEL_DIR=/models

# libgomp1: OpenMP runtime needed by the LightGBM and XGBoost wheels. If the Debian mirror is unreachable (offline
# build hosts), fall back to the identical runtime that the scikit-learn wheel bundles; the import check below makes
# the build fail loudly if neither works.
RUN (apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*) \
    || echo "apt-get unavailable: using the OpenMP runtime bundled with scikit-learn"

WORKDIR /srv
COPY requirements.txt .
# /opt/omp stays empty when apt worked; otherwise it holds scikit-learn's bundled libgomp under the usual name.
ENV LD_LIBRARY_PATH=/opt/omp
RUN pip install -r requirements.txt \
    && mkdir -p /opt/omp \
    && if ! ldconfig -p | grep -q 'libgomp.so.1 '; then \
         cp "$(python -c "import glob, os, sklearn; print(sorted(glob.glob(os.path.join(os.path.dirname(sklearn.__file__), '..', 'scikit_learn.libs', 'libgomp*.so*')))[0])")" /opt/omp/libgomp.so.1; \
       fi \
    && python -c "import lightgbm, xgboost; print('lightgbm', lightgbm.__version__, 'xgboost', xgboost.__version__)"

COPY app ./app

RUN useradd --create-home --uid 10002 fit && mkdir -p /models && chown -R fit /models /srv
USER fit

# Trained model artifacts (joblib); mount a volume so they survive container rebuilds.
VOLUME ["/models"]
EXPOSE 8200
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8200/health', timeout=4)"

# Predictions run in a thread pool; training runs in a background thread guarded by a Postgres advisory lock,
# so more workers or replicas are safe (GET /v1/models then reports lastResult of the worker that answers).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8200", "--workers", "1"]
