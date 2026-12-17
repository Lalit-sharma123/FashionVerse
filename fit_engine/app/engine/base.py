"""Engine interfaces: the context every predictor receives and the Predictor protocol."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol

from .measurements import chart_row_for


@dataclass
class FitContext:
    """Everything known about one (shopper, product) pair. Measurements in cm, weight in kg."""

    product_id: int = 0
    brand_id: Optional[int] = None
    category: str = ""
    name: str = ""
    garment_type: str = "top"
    sizes: list[str] = field(default_factory=list)  # sorted smallest first
    in_stock: bool = True
    brand_chart: dict[str, dict[str, float]] = field(default_factory=dict)
    chart_type: str = "body"  # applies to brand chart rows; standard rows are always body measurements
    fabric_stretch: str = "low"
    fit_type: str = "regular"
    fabric: str = ""
    has_fit_spec: bool = False
    body: dict[str, float] = field(default_factory=dict)  # chest, waist, ..., height, weight
    fit_preference: str = "regular"
    usual_top_size: str = ""
    usual_bottom_size: str = ""
    review_counts: dict[str, int] = field(default_factory=lambda: {"runs_small": 0, "true_to_size": 0, "runs_large": 0})
    feedback_counts: dict[str, int] = field(default_factory=lambda: {"tight": 0, "perfect": 0, "loose": 0})

    def chart_for(self, size: str) -> tuple[Optional[dict[str, float]], Optional[str], str]:
        """(row, source, chart_type) for a size; chart_type is 'body' for standard rows."""
        row, source = chart_row_for(size, self.brand_chart)
        return row, source, (self.chart_type if source == "brand" else "body")


@dataclass
class SizeScore:
    probabilities: dict[str, float]  # tight, perfect, loose; sums to 1


class Predictor(Protocol):
    """A fit engine: returns overall-fit probabilities for each size it can score."""

    type: str  # "rules" | "ml"
    label: str
    version: Optional[str]

    def predict(self, ctx: FitContext, sizes: list[str]) -> dict[str, SizeScore]:
        ...
