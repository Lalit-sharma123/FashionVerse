# FashionVerse AI service

A small FastAPI service that hosts the open-source vision models used by the FashionVerse backend. The backend
calls it over HTTP (`AI_SERVICE_URL`). It is **optional**: when it is down or a model is missing, the backend
uses its built-in fallbacks (heuristic colours/categories, 64-d colour/texture embeddings, rule-based stylist).

## Endpoints

| Method | Path | Input | Output |
|---|---|---|---|
| GET | `/health` | – | device, auth on/off, per-model `loaded` / `error` / `configured` |
| POST | `/v1/embed` | multipart `file` | `{model, dims, vector}` — FashionCLIP 512-d, L2-normalised |
| POST | `/v1/embed-text` | JSON `{text}` | `{model, dims, vector}` in the same space (text-to-image search) |
| POST | `/v1/classify` | multipart `file` | `{model, category: [{label, score}], pattern: [...], style: [...]}` (zero-shot) |
| POST | `/v1/detect` | multipart `file` | `{model, detections: [{label, confidence, box: [x1,y1,x2,y2]}]}` |
| POST | `/v1/remove-background` | multipart `file` | `image/png` with alpha |
| POST | `/v1/try-on` | multipart `person`, `garment`, optional `category` (`upper_body`/`lower_body`/`dresses`) | `image/png`; **501** if no try-on backend is configured |

Errors: `{"error": "..."}` with 400 (bad image), 401 (token), 413 (too large), 501 (not configured),
503 (model unavailable — missing package/weights or load failure; only that endpoint is affected).

Category labels returned by `/v1/classify` match the backend's wardrobe categories
(`shirts, t_shirts, jeans, trousers, dresses, skirts, jackets, coats, shoes, bags, watches, accessories,
ethnic_wear, sportswear`).

## Configuration (environment)

| Variable | Default | Purpose |
|---|---|---|
| `AI_SERVICE_TOKEN` | – | Shared secret; when set every `/v1/*` call needs header `X-AI-Token` (backend: `AI_SERVICE_TOKEN`) |
| `AI_DEVICE` | auto (`cuda` > `mps` > `cpu`) | Torch device |
| `CLIP_MODEL` | `patrickjohncyh/fashion-clip` | Hugging Face id for FashionCLIP |
| `DETECTOR_WEIGHTS` | – | Path to YOLO weights trained on clothing (e.g. DeepFashion2). No default: COCO weights don't detect garments |
| `DETECTOR_CONFIDENCE` | `0.35` | Detection threshold |
| `RMBG_MODEL` | `briaai/RMBG-2.0` | Background-removal model (any BiRefNet-compatible checkpoint) |
| `RMBG_INPUT_SIZE` | `1024` | Segmentation input resolution |
| `TRYON_ENDPOINT` / `TRYON_ENDPOINT_TOKEN` | – | URL of a self-hosted IDM-VTON / CatVTON server (multipart `person`, `garment`, `category` → image) |
| `TRYON_PIPELINE` | – | Or an in-process callable `pkg.module:fn(person, garment, category) -> PIL.Image` |
| `TRYON_TIMEOUT_SECONDS` | `240` | Try-on request timeout |
| `MAX_IMAGE_BYTES` / `MAX_IMAGE_SIDE` | 15 MB / 2048 px | Input limits (larger images are downscaled) |
| `INFERENCE_CONCURRENCY` | `2` | Concurrent inferences per worker |
| `HF_HOME` | `/models/hf` (Docker) | Model cache — mount a volume to avoid re-downloading |

`briaai/RMBG-2.0` is a gated model: accept its terms on Hugging Face and set `HF_TOKEN`.

## Running

```bash
# CPU
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8100

# Docker (CPU)
docker build -t fashionverse-ai .
docker run -p 8100:8100 -v fv-models:/models -e AI_SERVICE_TOKEN=change-me fashionverse-ai

# Docker (GPU)
docker build -t fashionverse-ai:gpu --build-arg BASE=pytorch/pytorch:2.4.0-cuda12.4-cudnn9-runtime --build-arg TORCH_INDEX= .
docker run --gpus all -p 8100:8100 -v fv-models:/models fashionverse-ai:gpu
```

Backend side: `AI_SERVICE_URL=http://ai:8100`, `AI_SERVICE_TOKEN=<same secret>`, `AI_SERVICE_TIMEOUT_SECONDS=30`.

## Hardware notes

* FashionCLIP (ViT-B/32, ~600 MB) runs acceptably on CPU (~100–300 ms/image); embeddings/classification are fine
  without a GPU.
* RMBG-2.0 at 1024 px: ~1–3 s/image on CPU, <150 ms on a modern GPU.
* YOLO detection is fast on CPU for small models (n/s variants).
* Diffusion try-on (IDM-VTON / CatVTON) effectively requires a GPU with 16–24 GB VRAM (CatVTON ~8 GB at fp16);
  run it as a separate server and point `TRYON_ENDPOINT` at it. The backend queues try-on jobs, so latency of
  tens of seconds is expected.
* Run one uvicorn worker per GPU; scale horizontally behind a load balancer.

## Licensing — read before production

| Component | Licence | Commercial use |
|---|---|---|
| FashionCLIP | MIT | yes |
| Ultralytics YOLO (library + official weights) | AGPL-3.0 | only under AGPL terms or with an Ultralytics Enterprise licence |
| BRIA RMBG-2.0 | CC BY-NC 4.0 | **no** without a commercial agreement with BRIA — consider an MIT alternative such as BiRefNet via `RMBG_MODEL` |
| IDM-VTON | CC BY-NC-SA 4.0 | **no** |
| CatVTON | non-commercial research licence | **verify** with the authors |

The service does not ship or download weights at build time; licences must be verified for each deployment.

## Privacy

The service is stateless: images are processed in memory and never written to disk or logged. Person photos
for try-on are handled by the backend (consent-gated, private storage, deleted after processing).
