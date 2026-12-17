"""Feature pipeline: cleaning, determinism, persistence."""
from __future__ import annotations

import io

import joblib
import numpy as np
import pandas as pd

from app.ml.features import FeaturePipeline, clean, prepare_training_frame, rows_to_frame
from app.ml.synthetic import generate


def test_cleaning_ranges():
    df = rows_to_frame([{"body_chest": 500, "body_waist": 155, "body_height": 172, "chart_chest": -3,
                         "fit_preference": "weird", "category": " Shirts ", "label": "perfect"}])
    out = clean(df)
    assert np.isnan(out.loc[0, "body_chest"])  # impossible -> missing
    assert out.loc[0, "body_waist"] == 150  # a little outside -> clipped
    assert out.loc[0, "body_height"] == 172
    assert np.isnan(out.loc[0, "chart_chest"])
    assert out.loc[0, "fit_preference"] == "regular"
    assert out.loc[0, "category"] == "shirts"


def test_rows_without_usable_area_are_dropped():
    rows = [{"body_chest": 90, "chart_chest": 100, "garment_type": "top", "size": "M", "label": "perfect"},
            {"body_chest": 90, "chart_waist": 80, "garment_type": "top", "size": "M", "label": "tight"},
            {"body_chest": 90, "chart_chest": 100, "garment_type": "top", "size": "M", "label": "nope"}]
    df, drops = prepare_training_frame(rows_to_frame(rows))
    assert len(df) == 1 and drops == {"input": 3, "badLabel": 1, "noUsableArea": 1, "kept": 1}


def test_pipeline_is_deterministic_and_survives_pickling():
    df, _ = prepare_training_frame(generate(600, seed=3))
    a = FeaturePipeline().fit(df)
    b = FeaturePipeline().fit(df)
    xa, xb = a.transform(df), b.transform(df)
    pd.testing.assert_frame_equal(xa, xb)
    buf = io.BytesIO()
    joblib.dump(a, buf)
    buf.seek(0)
    restored = joblib.load(buf)
    pd.testing.assert_frame_equal(restored.transform(df), xa)
    assert list(xa.columns) == a.columns
    # Unseen categories go to cat_other, column order is unchanged.
    odd = df.head(3).copy()
    odd["category"] = "never seen"
    xo = a.transform(odd)
    assert list(xo.columns) == a.columns and xo["cat_other"].eq(1).all()


def test_engineered_features():
    df, _ = prepare_training_frame(rows_to_frame([{
        "body_chest": 94, "chart_chest": 104, "chart_type": "garment", "fit_type": "regular", "garment_type": "top",
        "body_height": 170, "body_weight": 65, "size": "M", "size_index": 1, "n_sizes": 4, "label": "perfect"}]))
    x = FeaturePipeline().fit(df).transform(df).iloc[0]
    assert x["room_chest"] == 10 and x["dev_chest"] == 1 and x["missing_shoulder"] == 1
    assert round(x["bmi"], 1) == 22.5 and x["size_rank"] == 3 and abs(x["size_position"] - 1 / 3) < 1e-9
