"""FashionCLIP (`patrickjohncyh/fashion-clip`, MIT licence) — image/text embeddings and zero-shot labels.

Loaded with Hugging Face transformers (`CLIPModel` / `CLIPProcessor`). Embeddings are L2-normalised
512-d vectors; zero-shot classification is a softmax over prompt similarities.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from PIL import Image

from app.models import LazyModel, device

MODEL_NAME = os.environ.get("CLIP_MODEL", "patrickjohncyh/fashion-clip")

# Must match the backend's wardrobe categories (app/ai/stylist_rules.py WARDROBE_CATEGORIES).
CATEGORY_PROMPTS = {
    "shirts": "a shirt", "t_shirts": "a t-shirt", "jeans": "a pair of jeans", "trousers": "a pair of trousers",
    "dresses": "a dress", "skirts": "a skirt", "jackets": "a jacket", "coats": "a coat",
    "shoes": "a pair of shoes", "bags": "a bag", "watches": "a wrist watch",
    "accessories": "a fashion accessory such as jewellery, a belt, a scarf or sunglasses",
    "ethnic_wear": "indian ethnic wear such as a kurta, saree or lehenga", "sportswear": "sportswear or gym clothes",
}
PATTERN_PROMPTS = {
    "solid": "a solid colour garment", "striped": "a striped garment", "checked": "a checked or plaid garment",
    "floral": "a floral print garment", "printed": "a graphic printed garment", "polka dot": "a polka dot garment",
    "embroidered": "an embroidered garment", "colour-block": "a colour-block garment", "denim": "a denim garment",
    "textured": "a knitted or textured garment",
}
STYLE_PROMPTS = {
    "minimalist": "a minimalist outfit", "classic": "a classic timeless outfit", "smart casual": "a smart casual outfit",
    "streetwear": "a streetwear outfit", "ethnic": "a traditional indian ethnic outfit", "bohemian": "a bohemian outfit",
    "athleisure": "an athleisure outfit", "formal": "a formal business outfit", "party": "a party outfit",
    "vintage": "a vintage retro outfit",
}


@dataclass
class _Clip:
    model: Any
    processor: Any
    device: str
    text_cache: dict[tuple[str, ...], Any]


def _load() -> _Clip:
    import torch
    from transformers import CLIPModel, CLIPProcessor

    dev = device()
    model = CLIPModel.from_pretrained(MODEL_NAME).to(dev).eval()
    processor = CLIPProcessor.from_pretrained(MODEL_NAME)
    torch.set_grad_enabled(False)
    return _Clip(model, processor, dev, {})


clip_model: LazyModel[_Clip] = LazyModel("fashion-clip", _load)


def _normalise(t: Any) -> Any:
    return t / t.norm(dim=-1, keepdim=True)


def embed_image(image: Image.Image) -> list[float]:
    c = clip_model.get()
    import torch

    inputs = c.processor(images=image.convert("RGB"), return_tensors="pt").to(c.device)
    with torch.inference_mode():
        feats = c.model.get_image_features(**inputs)
    return _normalise(feats)[0].float().cpu().tolist()


def _text_features(prompts: tuple[str, ...]) -> Any:
    c = clip_model.get()
    import torch

    cached = c.text_cache.get(prompts)
    if cached is not None:
        return cached
    inputs = c.processor(text=list(prompts), return_tensors="pt", padding=True, truncation=True).to(c.device)
    with torch.inference_mode():
        feats = _normalise(c.model.get_text_features(**inputs))
    if len(c.text_cache) < 64:
        c.text_cache[prompts] = feats
    return feats


def embed_text(text: str) -> list[float]:
    return _text_features((text,))[0].float().cpu().tolist()


def zero_shot(image_vector: list[float], prompts: dict[str, str], top_k: int = 5) -> list[dict[str, float]]:
    c = clip_model.get()
    import torch

    labels = list(prompts)
    text_feats = _text_features(tuple(f"a photo of {prompts[label]}" for label in labels))
    img = torch.tensor([image_vector], device=c.device, dtype=text_feats.dtype)
    scale = c.model.logit_scale.exp()
    probs = (scale * img @ text_feats.T).softmax(dim=-1)[0].float().cpu().tolist()
    ranked = sorted(zip(labels, probs, strict=True), key=lambda x: x[1], reverse=True)[:top_k]
    return [{"label": label, "score": round(p, 4)} for label, p in ranked]


def classify(image: Image.Image) -> dict[str, Any]:
    vector = embed_image(image)
    return {
        "model": MODEL_NAME,
        "category": zero_shot(vector, CATEGORY_PROMPTS),
        "pattern": zero_shot(vector, PATTERN_PROMPTS, top_k=3),
        "style": zero_shot(vector, STYLE_PROMPTS, top_k=3),
    }
