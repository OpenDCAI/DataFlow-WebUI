"""VBench binary dynamic degree using RAFT optical flow."""

from __future__ import annotations

from math import fsum

from ._utils import flatten_numbers, numpy_array


class Metric:
    """Uniform binary RAFT scorer with an injectable flow estimator."""

    name = "dynamic_degree"

    def __init__(
        self,
        flow_estimator=None,
        *,
        fps=None,
        registry=None,
        model=None,
        device="cuda",
        batch_size: int = 32,
        weights_dir=None,
    ):
        self.flow_estimator = flow_estimator
        self.fps = fps
        self.registry = registry
        self.model = model
        self.device = str(device)
        self.batch_size = batch_size
        self.weights_dir = weights_dir

    def score(self, frames, meta=None) -> float:
        """Score one frame tensor, reading FPS from ``meta`` when necessary."""
        fps = self.fps
        if fps is None and meta is not None:
            if isinstance(meta, dict):
                fps = meta.get("fps")
            else:
                fps = getattr(meta, "fps", None)
        if fps is None:
            raise ValueError("dynamic_degree requires meta['fps'] or fps=")
        if self.flow_estimator is not None:
            return score_frames(
                frames,
                fps=float(fps),
                flow_estimator=self.flow_estimator,
            )
        if self.model is None:
            if self.registry is None:
                from ..models import ModelRegistry

                self.registry = ModelRegistry(self.device, self.weights_dir)
            self.model = self.registry.raft()
            self.device = self.registry.device
        return compute(
            frames,
            fps=float(fps),
            model=self.model,
            device=self.device,
            batch_size=self.batch_size,
        )


def sampling_interval(fps: float) -> int:
    """Return VBench's approximately-8-FPS sampling interval."""
    if fps <= 0:
        raise ValueError("fps must be positive")
    return max(1, round(float(fps) / 8.0))


def top_five_percent_mean_python(magnitudes) -> float:
    """Dependency-free mean of the largest five-percent slice."""
    values = sorted(flatten_numbers(magnitudes), reverse=True)
    cut_index = int(len(values) * 0.05)
    if cut_index == 0:
        # NumPy's mean of the same empty official slice is NaN.
        return float("nan")
    return fsum(values[:cut_index]) / cut_index


def top_five_percent_mean(magnitudes) -> float:
    """Mean of the largest ``int(num_pixels * 0.05)`` magnitudes."""
    magnitude_array = numpy_array(magnitudes)
    if magnitude_array is None:
        return top_five_percent_mean_python(magnitudes)

    numpy, values = magnitude_array
    values = values.astype(numpy.float64, copy=False).reshape(-1)
    cut_index = int(values.size * 0.05)
    if cut_index == 0:
        return float("nan")
    top_values = numpy.partition(values, values.size - cut_index)[-cut_index:]
    return float(top_values.mean(dtype=numpy.float64))


def dynamic_parameters(scale: float, frame_count: int) -> tuple[float, int]:
    """Return VBench's resolution- and sampled-length-scaled parameters."""
    if scale <= 0:
        raise ValueError("scale must be positive")
    if frame_count < 0:
        raise ValueError("frame_count must not be negative")
    threshold = 6.0 * (float(scale) / 256.0)
    count_num = round(4 * (int(frame_count) / 16.0))
    return threshold, count_num


def score_flow_sequence(
    frame_scores,
    *,
    scale: float,
    frame_count: int,
) -> float:
    """Return VBench's per-video binary score as ``1.0`` or ``0.0``."""
    threshold, count_num = dynamic_parameters(scale, frame_count)
    count = 0
    for score in frame_scores:
        if float(score) > threshold:
            count += 1
        # Preserve the official loop placement, including count_num == 0.
        if count >= count_num:
            return 1.0
    return 0.0


def score_frames(frames, *, fps: float, flow_estimator) -> float:
    """Dependency-free adapter for tests and custom flow estimators.

    ``flow_estimator`` receives each sampled consecutive frame pair and returns
    either a scalar top-5% magnitude or a sequence of pixel magnitudes.
    """
    interval = sampling_interval(fps)
    sampled = frames[::interval]
    if len(sampled) == 0:
        raise ValueError("dynamic_degree requires at least one frame")
    first_frame = sampled[0]
    if hasattr(first_frame, "shape"):
        height, width = first_frame.shape[-2:]
    else:
        dimensions = []
        nested = first_frame
        while isinstance(nested, (list, tuple)) and nested:
            dimensions.append(len(nested))
            nested = nested[0]
        if len(dimensions) < 2:
            raise ValueError("frames must expose spatial height and width")
        height, width = dimensions[-2:]
    scale = min(int(height), int(width))
    scores = []
    for first, second in zip(sampled[:-1], sampled[1:]):
        output = flow_estimator(first, second)
        if isinstance(output, (int, float)):
            scores.append(float(output))
        else:
            scores.append(top_five_percent_mean(output))
    return score_flow_sequence(scores, scale=scale, frame_count=len(sampled))


def _flow_tensor_score(flow):
    """Torch implementation of the exact top-5% flow reduction."""
    import torch

    radius = torch.sqrt(flow[:, 0].square() + flow[:, 1].square())
    flat = radius.reshape(-1)
    cut_index = int(flat.numel() * 0.05)
    if cut_index == 0:
        return flat.new_tensor(float("nan"))
    return torch.topk(flat, cut_index, largest=True).values.mean()


def compute(frames, *, fps: float, model, device, batch_size: int = 32) -> float:
    """Sample at ~8 FPS, run RAFT, and emit VBench's boolean video score."""
    del batch_size  # RAFT is intentionally evaluated pair-by-pair.
    try:
        import torch
        from vbench.third_party.RAFT.core.utils_core.utils import InputPadder
    except ImportError as exc:
        raise RuntimeError(
            "dynamic_degree requires PyTorch and the `vbench` package"
        ) from exc

    interval = sampling_interval(fps)
    sampled = frames[::interval]
    if len(sampled) == 0:
        raise ValueError("dynamic_degree requires at least one frame")
    scale = min(int(sampled.shape[-2]), int(sampled.shape[-1]))
    frame_scores = []
    with torch.inference_mode():
        for first, second in zip(sampled[:-1], sampled[1:]):
            image1 = first.unsqueeze(0).to(device)
            image2 = second.unsqueeze(0).to(device)
            padder = InputPadder(image1.shape)
            image1, image2 = padder.pad(image1, image2)
            _, flow_up = model(image1, image2, iters=20, test_mode=True)
            frame_scores.append(_flow_tensor_score(flow_up))
    if frame_scores:
        frame_scores = torch.stack(frame_scores).cpu().tolist()
    return score_flow_sequence(
        frame_scores,
        scale=scale,
        frame_count=len(sampled),
    )


__all__ = [
    "Metric",
    "compute",
    "dynamic_parameters",
    "sampling_interval",
    "score_flow_sequence",
    "score_frames",
    "top_five_percent_mean",
    "top_five_percent_mean_python",
]
