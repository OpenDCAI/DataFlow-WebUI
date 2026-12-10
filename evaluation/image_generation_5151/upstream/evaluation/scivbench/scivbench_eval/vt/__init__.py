"""VBench-based Vision Tools (VT) scoring.

The metric modules keep their scalar formulas importable without PyTorch so
formula-level tests and downstream score processing can run on CPU-only
machines.  Model and video dependencies are imported only when inference is
requested.
"""

from __future__ import annotations

from collections.abc import Mapping
from math import fsum, isfinite


METRIC_NAMES = (
    "subject_consistency",
    "background_consistency",
    "motion_smoothness",
    "dynamic_degree",
    "aesthetic_quality",
    "imaging_quality",
)


def composite_score(scores: Mapping[str, float]) -> float:
    """Return the unweighted mean of the six already-normalized VT metrics."""
    missing = [name for name in METRIC_NAMES if name not in scores]
    if missing:
        raise ValueError(
            "VT requires all six metrics; missing: " + ", ".join(missing)
        )

    values = []
    for name in METRIC_NAMES:
        value = float(scores[name])
        if not isfinite(value):
            raise ValueError(f"{name} must be finite, got {value!r}")
        values.append(value)
    return fsum(values) / len(METRIC_NAMES)


__all__ = ["METRIC_NAMES", "composite_score"]
