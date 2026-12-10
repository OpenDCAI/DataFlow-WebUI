"""VBench aesthetic quality using CLIP ViT-L/14 and the LAION head."""

from __future__ import annotations

from ._utils import mean, to_python


class Metric:
    """Uniform aesthetic scorer with an injectable raw frame predictor."""

    name = "aesthetic_quality"

    def __init__(
        self,
        predictor=None,
        *,
        registry=None,
        clip_model=None,
        aesthetic_model=None,
        device="cuda",
        batch_size: int = 32,
        weights_dir=None,
    ):
        self.predictor = predictor
        self.registry = registry
        self.clip_model = clip_model
        self.aesthetic_model = aesthetic_model
        self.device = str(device)
        self.batch_size = batch_size
        self.weights_dir = weights_dir

    def score(self, frames, meta=None) -> float:
        """Score one ``T,C,H,W`` frame tensor; ``meta`` is accepted uniformly."""
        del meta
        if self.predictor is not None:
            return score_frames(frames, self.predictor)
        if self.registry is None and (
            self.clip_model is None or self.aesthetic_model is None
        ):
            from ..models import ModelRegistry

            self.registry = ModelRegistry(self.device, self.weights_dir)
        if self.clip_model is None:
            self.clip_model = self.registry.clip_l14()
        if self.aesthetic_model is None:
            self.aesthetic_model = self.registry.aesthetic_head()
        if self.registry is not None:
            self.device = self.registry.device
        return compute(
            frames,
            clip_model=self.clip_model,
            aesthetic_model=self.aesthetic_model,
            device=self.device,
            batch_size=self.batch_size,
        )


def score_predictions(raw_scores) -> float:
    """Divide LAION predictions by 10, then average over video frames."""
    values = to_python(raw_scores)
    if not isinstance(values, (list, tuple)):
        values = [values]

    flattened = []

    def visit(item):
        if isinstance(item, (list, tuple)):
            for child in item:
                visit(child)
        else:
            flattened.append(float(item) / 10.0)

    visit(values)
    return mean(flattened, label="aesthetic frame scores")


def score_frames(frames, predictor) -> float:
    """Dependency-free adapter for a stub or custom frame predictor."""
    return score_predictions(predictor(frames))


def compute(
    frames,
    *,
    clip_model,
    aesthetic_model,
    device,
    batch_size: int = 32,
) -> float:
    """Run VBench's normalized CLIP features through the LAION linear head."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError("aesthetic_quality inference requires PyTorch") from exc

    from ..video_io import clip_transform

    images = clip_transform(frames)
    predictions = []
    with torch.inference_mode():
        for start in range(0, len(images), batch_size):
            batch = images[start : start + batch_size].to(device)
            features = clip_model.encode_image(batch).to(torch.float32)
            features = torch.nn.functional.normalize(features, dim=-1, p=2)
            scores = aesthetic_model(features).squeeze(dim=-1)
            predictions.extend(scores.detach().cpu().tolist())
    return score_predictions(predictions)


__all__ = [
    "Metric",
    "compute",
    "score_frames",
    "score_predictions",
]
