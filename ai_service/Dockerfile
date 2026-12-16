# FashionVerse AI service.
# CPU image by default; for GPU build with:
#   docker build --build-arg BASE=pytorch/pytorch:2.4.0-cuda12.4-cudnn9-runtime --build-arg TORCH_INDEX= .
# and run with `--gpus all`.
ARG BASE=python:3.12-slim
FROM ${BASE}

ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HF_HOME=/models/hf \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN if [ -n "$TORCH_INDEX" ]; then pip install torch torchvision --index-url "$TORCH_INDEX"; fi \
    && pip install -r requirements.txt

COPY app ./app

RUN useradd --create-home --uid 10001 ai && mkdir -p /models && chown -R ai /models /srv
USER ai

# Model weights are downloaded to $HF_HOME on first use; mount a volume at /models to persist them.
VOLUME ["/models"]
EXPOSE 8100
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=4)"

# One worker per GPU: each worker holds its own copy of the models.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8100", "--workers", "1"]
