"""Request / response models (see API.md)."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class BodyIn(BaseModel):
    """Body measurements in cm (weight in kg). Any field overrides the stored profile."""

    model_config = ConfigDict(extra="ignore")

    heightCm: Optional[float] = Field(None, gt=0, le=300)
    weightKg: Optional[float] = Field(None, gt=0, le=400)
    chestCm: Optional[float] = Field(None, gt=0, le=300)
    waistCm: Optional[float] = Field(None, gt=0, le=300)
    hipCm: Optional[float] = Field(None, gt=0, le=300)
    shoulderCm: Optional[float] = Field(None, gt=0, le=150)
    inseamCm: Optional[float] = Field(None, gt=0, le=200)
    sleeveCm: Optional[float] = Field(None, gt=0, le=150)
    fitPreference: Optional[Literal["slim", "regular", "relaxed"]] = None
    usualTopSize: Optional[str] = Field(None, max_length=20)
    usualBottomSize: Optional[str] = Field(None, max_length=20)


class PredictIn(BaseModel):
    productId: int = Field(..., ge=1)
    userId: Optional[int] = Field(None, ge=1)
    body: Optional[BodyIn] = None
    log: bool = True


class AreaOut(BaseModel):
    area: str
    fit: Literal["tight", "regular", "loose"]
    bodyCm: float
    garmentCm: float
    chartCm: float  # addition: the value as listed in the chart (garmentCm is the estimated garment size)
    easeCm: float
    note: str


class SizeOut(BaseModel):
    size: str
    available: bool
    fit: Optional[Literal["tight", "perfect", "loose"]]
    probabilities: Optional[Dict[str, float]]
    areas: List[AreaOut]


class EngineOut(BaseModel):
    type: Literal["rules", "ml"]
    modelVersion: Optional[str]
    label: str


class PredictOut(BaseModel):
    productId: int
    predictionId: Optional[int]
    garmentType: Literal["top", "dress", "bottom", "none"]
    applicable: bool
    hasProfile: bool
    needsProfile: bool
    missingMeasurements: List[str]
    recommendedSize: Optional[str]
    confidence: float
    engine: EngineOut
    chart: Dict[str, Optional[str]]
    fabric: Dict[str, Any]
    basis: Literal["measurements", "usual_size", "one_size", "none"]  # addition
    sizes: List[SizeOut]
    explanation: List[str]
    measurementWarnings: List[str] = []
    reviewSignal: Dict[str, Any]
    feedbackSignal: Dict[str, int]


class TrainIn(BaseModel):
    force: bool = False
    source: Literal["production", "synthetic"] = "production"
    samples: Optional[int] = Field(None, ge=200, le=200_000)  # addition: synthetic sample count
