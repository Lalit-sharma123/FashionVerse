"""Background removal with BRIA RMBG-2.0 (`briaai/RMBG-2.0`) via transformers.

LICENCE WARNING: RMBG-2.0 weights are released under CC BY-NC 4.0 (non-commercial); commercial use
requires an agreement with BRIA. Verify licensing before production use, or point `RMBG_MODEL` at a
permissively-licensed alternative with the same interface (e.g. `briaai/RMBG-1.4` has its own terms;
`ZhengPeng7/BiRefNet` is MIT).
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass
from typing import Any

from PIL import Image

from app.models import LazyModel, device

MODEL_NAME = os.environ.get("RMBG_MODEL", "briaai/RMBG-2.0")
INPUT_SIZE = int(os.environ.get("RMBG_INPUT_SIZE", "1024"))


@dataclass
class _Seg:
    model: Any
    transform: Any
    device: str


def _load() -> _Seg:
    import torch
    from torchvision import transforms
    from transformers import AutoModelForImageSegmentation

    dev = device()
    model = AutoModelForImageSegmentation.from_pretrained(MODEL_NAME, trust_remote_code=True).to(dev).eval()
    if dev.startswith("cuda"):
        torch.set_float32_matmul_precision("high")
    transform = transforms.Compose([
        transforms.Resize((INPUT_SIZE, INPUT_SIZE)),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    return _Seg(model, transform, dev)


segmenter_model: LazyModel[_Seg] = LazyModel("rmbg", _load)


def remove_background(image: Image.Image) -> bytes:
    """PNG bytes with the background made transparent (alpha = predicted foreground mask)."""
    seg = segmenter_model.get()
    import torch
    from torchvision.transforms.functional import to_pil_image

    rgb = image.convert("RGB")
    batch = seg.transform(rgb).unsqueeze(0).to(seg.device)
    with torch.inference_mode():
        output = seg.model(batch)
    # RMBG-2.0 / BiRefNet return a list of side outputs; the last is the final prediction.
    pred = output[-1] if isinstance(output, list | tuple) else output
    mask = pred.sigmoid()[0].squeeze().float().cpu()
    alpha = to_pil_image(mask).resize(rgb.size, Image.Resampling.BILINEAR)
    cutout = rgb.copy()
    cutout.putalpha(alpha)
    buf = io.BytesIO()
    cutout.save(buf, "PNG", optimize=True)
    return buf.getvalue()
