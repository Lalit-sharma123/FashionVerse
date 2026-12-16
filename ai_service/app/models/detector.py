"""Clothing / accessory detection with an Ultralytics YOLO model.

Weights are configurable (`DETECTOR_WEIGHTS`): e.g. a YOLOv8/YOLO11 model fine-tuned on DeepFashion2 or
a fashion-accessories dataset. Generic COCO weights are not useful for garments, so there is no default:
without weights the endpoint answers 503 and the backend uses its heuristics.
Note: Ultralytics is AGPL-3.0 — check licensing before commercial deployment (or use an Enterprise licence).
"""

from __future__ import annotations

import os
from typing import Any

from PIL import Image

from app.models import LazyModel, ModelUnavailable, device

WEIGHTS = os.environ.get("DETECTOR_WEIGHTS", "")
CONFIDENCE = float(os.environ.get("DETECTOR_CONFIDENCE", "0.35"))


def _load() -> Any:
    if not WEIGHTS:
        raise ModelUnavailable("detector: DETECTOR_WEIGHTS is not set")
    if not os.path.exists(WEIGHTS):
        raise ModelUnavailable(f"detector: weights not found at {WEIGHTS}")
    from ultralytics import YOLO

    return YOLO(WEIGHTS)


detector_model: LazyModel[Any] = LazyModel("yolo-detector", _load)


def model_name() -> str:
    return f"yolo:{os.path.basename(WEIGHTS)}" if WEIGHTS else "yolo"


def detect(image: Image.Image, max_detections: int = 30) -> dict[str, Any]:
    model = detector_model.get()
    results = model.predict(image.convert("RGB"), conf=CONFIDENCE, device=device(), verbose=False,
                            max_det=max_detections)
    detections: list[dict[str, Any]] = []
    for result in results:
        names = result.names
        boxes = result.boxes
        if boxes is None:
            continue
        for xyxy, cls, conf in zip(boxes.xyxy.tolist(), boxes.cls.tolist(), boxes.conf.tolist(), strict=True):
            detections.append({"label": str(names[int(cls)]), "confidence": round(float(conf), 4),
                               "box": [round(float(v), 1) for v in xyxy]})
    detections.sort(key=lambda d: d["confidence"], reverse=True)
    return {"model": model_name(), "detections": detections}
