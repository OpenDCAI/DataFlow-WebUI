"""VBench technical imaging quality using MUSIQ with SPAQ weights."""

from __future__ import annotations

from ._utils import flatten_numbers, mean


class Metric:
    """Uniform MUSIQ scorer with an injectable raw frame predictor."""

    name = "imaging_quality"

    def __init__(
        self,
        predictor=None,
        *,
        registry=None,
        model=None,
        device="cuda",
        batch_size: int = 32,
        weights_dir=None,
    ):
        self.predictor = predictor
        self.registry = registry
        self.model = model
        self.device = str(device)
        self.batch_size = batch_size
        self.weights_dir = weights_dir

    def score(self, frames, meta=None) -> float:
        """Score one ``T,C,H,W`` frame tensor; ``meta`` is accepted uniformly."""
        del meta
        if self.predictor is not None:
            return score_frames(frames, self.predictor)
        if self.model is None:
            if self.registry is None:
                from ..models import ModelRegistry

                self.registry = ModelRegistry(self.device, self.weights_dir)
            self.model = self.registry.musiq()
            self.device = self.registry.device
        return compute(
            frames,
            model=self.model,
            device=self.device,
            batch_size=self.batch_size,
        )


def score_predictions(raw_scores) -> float:
    """Average MUSIQ's per-frame 0--100 predictions, then divide by 100."""
    return mean(
        flatten_numbers(raw_scores),
        label="MUSIQ frame scores",
    ) / 100.0


def score_frames(frames, predictor) -> float:
    """Dependency-free adapter for a stub or custom frame predictor."""
    return score_predictions(predictor(frames))


def compute(frames, *, model, device, batch_size: int = 32) -> float:
    """Apply VBench ``longer`` preprocessing and score every frame."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError("imaging_quality inference requires PyTorch") from exc

    from ..video_io import musiq_transform

    images = musiq_transform(frames)
    predictions = []
    with torch.inference_mode():
        for start in range(0, len(images), batch_size):
            output = model(images[start : start + batch_size].to(device))
            predictions.extend(output.detach().float().cpu().reshape(-1).tolist())
    return score_predictions(predictions)


__all__ = [
    "Metric",
    "compute",
    "score_frames",
    "score_predictions",
]
