"""VBench motion smoothness using AMT-S midpoint interpolation."""

from __future__ import annotations

from math import floor, fsum, sqrt

from ._utils import flatten_numbers, numpy_array


class Metric:
    """Uniform AMT-S scorer with an injectable midpoint interpolator."""

    name = "motion_smoothness"

    def __init__(
        self,
        interpolator=None,
        *,
        registry=None,
        model=None,
        device="cuda",
        batch_size: int = 32,
        weights_dir=None,
    ):
        self.interpolator = interpolator
        self.registry = registry
        self.model = model
        self.device = str(device)
        self.batch_size = batch_size
        self.weights_dir = weights_dir

    def score(self, frames, meta=None) -> float:
        """Score one ``T,C,H,W`` frame tensor; ``meta`` is accepted uniformly."""
        del meta
        if self.interpolator is not None:
            return score_frames(frames, self.interpolator)
        if self.model is None:
            if self.registry is None:
                from ..models import ModelRegistry

                self.registry = ModelRegistry(self.device, self.weights_dir)
            self.model = self.registry.amt_s()
            self.device = self.registry.device
        return compute(
            frames,
            model=self.model,
            device=self.device,
            batch_size=self.batch_size,
        )


def mean_absolute_difference_python(original, interpolated) -> float:
    """Dependency-free mean absolute difference for nested numeric data."""
    original_values = flatten_numbers(original)
    interpolated_values = flatten_numbers(interpolated)
    if len(original_values) != len(interpolated_values):
        raise ValueError("original and interpolated frames must have equal size")
    if not original_values:
        raise ValueError("frames must not be empty")
    return fsum(
        abs(left - right)
        for left, right in zip(original_values, interpolated_values)
    ) / len(original_values)


def mean_absolute_difference(original, interpolated) -> float:
    """Mean absolute pixel difference for one equally-sized frame pair.

    Numeric ndarray-like inputs use a vectorized float64 reduction. Plain
    Python sequences and environments without NumPy retain the original
    dependency-free formula.
    """
    original_array = numpy_array(original)
    interpolated_array = numpy_array(interpolated)
    if original_array is None or interpolated_array is None:
        return mean_absolute_difference_python(original, interpolated)

    numpy, original_values = original_array
    _, interpolated_values = interpolated_array
    original_values = original_values.reshape(-1)
    interpolated_values = interpolated_values.reshape(-1)
    if original_values.size != interpolated_values.size:
        raise ValueError("original and interpolated frames must have equal size")
    if original_values.size == 0:
        raise ValueError("frames must not be empty")

    # Subtract in float64 so unsigned image data cannot wrap around.
    difference = numpy.subtract(
        original_values,
        interpolated_values,
        dtype=numpy.float64,
    )
    numpy.abs(difference, out=difference)
    return float(difference.mean(dtype=numpy.float64))


def score_reconstructions(original_middle_frames, interpolated_frames) -> float:
    """Compute ``(255 - mean_absdiff) / 255`` over reconstructed frames."""
    originals = list(original_middle_frames)
    interpolated = list(interpolated_frames)
    if len(originals) != len(interpolated):
        raise ValueError(
            "original and interpolated frame sequences must have equal length"
        )
    if not originals:
        raise ValueError("motion_smoothness requires a reconstructable middle frame")
    errors = [
        mean_absolute_difference(original, prediction)
        for original, prediction in zip(originals, interpolated)
    ]
    error = fsum(errors) / len(errors)
    return (255.0 - error) / 255.0


def score_frames(frames, interpolator) -> float:
    """Dependency-free every-other-frame adapter for a stub interpolator."""
    anchors = frames[0::2]
    if len(anchors) < 2:
        raise ValueError("motion_smoothness requires at least three frames")
    predictions = [
        interpolator(first, second, 0.5)
        for first, second in zip(anchors[:-1], anchors[1:])
    ]
    originals = frames[1::2][: len(predictions)]
    return score_reconstructions(originals, predictions)


def _amt_scale(inputs, device, torch) -> float:
    """Reproduce VBench AMT's VRAM-aware scale calculation."""
    device_name = str(device)
    if device_name.startswith("cuda"):
        anchor_resolution = 1024 * 512
        anchor_memory = 1500 * 1024**2
        anchor_memory_bias = 2500 * 1024**2
        available = torch.cuda.get_device_properties(device).total_memory
    else:
        anchor_resolution = 8192 * 8192
        anchor_memory = 1
        anchor_memory_bias = 0
        available = 1

    height, width = inputs[0].shape[-2:]
    scale = (
        anchor_resolution
        / (height * width)
        * sqrt((available - anchor_memory_bias) / anchor_memory)
    )
    scale = 1.0 if scale > 1.0 else scale
    return 1.0 / floor(1.0 / sqrt(scale) * 16.0) * 16.0


def compute(frames, *, model, device, batch_size: int = 32) -> float:
    """Reconstruct dropped middle frames with AMT-S at ``embt=0.5``."""
    del batch_size  # AMT-S follows the official pairwise loop.
    try:
        import torch
        from vbench.third_party.amt.utils.utils import (
            InputPadder,
            check_dim_and_resize,
            img2tensor,
            tensor2img,
        )
    except ImportError as exc:
        raise RuntimeError(
            "motion_smoothness requires PyTorch and the `vbench` package"
        ) from exc

    if len(frames) < 3:
        raise ValueError("motion_smoothness requires at least three frames")
    numpy_frames = [
        frame.permute(1, 2, 0)
        .detach()
        .cpu()
        .numpy()
        .clip(0, 255)
        .astype("uint8")
        for frame in frames
    ]
    anchor_frames = numpy_frames[0::2]
    inputs = [img2tensor(frame).to(device) for frame in anchor_frames]
    if len(inputs) < 2:
        raise ValueError("motion_smoothness requires at least two anchor frames")
    inputs = check_dim_and_resize(inputs)
    scale = _amt_scale(inputs, device, torch)
    padding = int(16 / scale)
    padder = InputPadder(inputs[0].shape, padding)
    inputs = padder.pad(*inputs)
    embt = torch.tensor(0.5, dtype=torch.float32, device=device).view(1, 1, 1, 1)

    predictions = []
    with torch.inference_mode():
        for first, second in zip(inputs[:-1], inputs[1:]):
            prediction = model(
                first,
                second,
                embt,
                scale_factor=scale,
                eval=True,
            )["imgt_pred"]
            predictions.append(prediction)

    # Keep interpolation outputs on-device through the loop, then perform one
    # batched device-to-host transfer instead of synchronizing on every pair.
    prediction_batch = torch.cat(predictions, dim=0)
    prediction_batch = padder.unpad(prediction_batch).cpu()
    predicted_middle_frames = [
        tensor2img(prediction.unsqueeze(0))
        for prediction in prediction_batch
    ]
    original_middle_frames = numpy_frames[1::2][
        : len(predicted_middle_frames)
    ]
    return score_reconstructions(
        original_middle_frames,
        predicted_middle_frames,
    )


__all__ = [
    "Metric",
    "compute",
    "mean_absolute_difference",
    "mean_absolute_difference_python",
    "score_frames",
    "score_reconstructions",
]
