"""Dependency-free helpers shared by VT metric formulas."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from math import fsum, sqrt


def numpy_array(value):
    """Return ``(numpy, array)`` for numeric ndarray-like input, if available.

    Plain Python sequences intentionally stay on the dependency-free formula
    path. NumPy is imported lazily so every metric module remains importable in
    lightweight CPU-only environments where NumPy or PyTorch is absent.
    """
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return None
    if not hasattr(value, "__array__"):
        return None
    try:
        import numpy
    except ImportError:
        return None
    try:
        array = numpy.asarray(value)
    except (TypeError, ValueError):
        return None
    if array.dtype.kind not in "buif":
        return None
    return numpy, array


def to_python(value):
    """Detach a tensor-like value and convert it to Python containers."""
    if hasattr(value, "detach"):
        value = value.detach()
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "tolist"):
        value = value.tolist()
    return value


def vector(value) -> list[float]:
    value = to_python(value)
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise TypeError("feature vectors must be one-dimensional sequences")
    if value and isinstance(value[0], Sequence):
        if len(value) != 1:
            raise ValueError("expected one feature vector")
        value = value[0]
    return [float(item) for item in value]


def normalized(value) -> list[float]:
    values = vector(value)
    norm = sqrt(fsum(item * item for item in values))
    if norm == 0.0:
        return [0.0 for _ in values]
    return [item / norm for item in values]


def dot(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ValueError("feature vectors must have equal dimensions")
    return fsum(a * b for a, b in zip(left, right))


def consistency_score(features: Iterable) -> float:
    """VBench first-frame/consecutive-frame consistency formula."""
    rows = [normalized(feature) for feature in features]
    if len(rows) < 2:
        raise ValueError("consistency metrics require at least two frames")

    first = rows[0]
    previous = rows[0]
    terms = []
    for current in rows[1:]:
        sim_previous = max(0.0, dot(previous, current))
        sim_first = max(0.0, dot(first, current))
        terms.append((sim_previous + sim_first) / 2.0)
        previous = current

    return fsum(terms) / (len(rows) - 1)


def flatten_numbers(value) -> list[float]:
    """Flatten nested Python/tensor-like numeric data without NumPy or torch."""
    value = to_python(value)
    flattened = []

    def visit(item):
        if isinstance(item, Sequence) and not isinstance(item, (str, bytes)):
            for child in item:
                visit(child)
        else:
            flattened.append(float(item))

    visit(value)
    return flattened


def mean(values: Iterable[float], *, label: str = "values") -> float:
    values = [float(value) for value in values]
    if not values:
        raise ValueError(f"{label} must not be empty")
    return fsum(values) / len(values)
