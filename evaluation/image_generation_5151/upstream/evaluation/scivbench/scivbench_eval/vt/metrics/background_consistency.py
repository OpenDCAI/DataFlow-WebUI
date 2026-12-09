"""VBench background consistency using CLIP ViT-B/32 features."""

from __future__ import annotations

from ._utils import consistency_score


class Metric:
    """Uniform background-consistency scorer with injectable test features."""

    name = "background_consistency"

    def __init__(
        self,
        feature_extractor=None,
        *,
        registry=None,
        model=None,
        device="cuda",
        batch_size: int = 32,
        weights_dir=None,
    ):
        self.feature_extractor = feature_extractor
        self.registry = registry
        self.model = model
        self.device = str(device)
        self.batch_size = batch_size
        self.weights_dir = weights_dir

    def score(self, frames, meta=None) -> float:
        """Score one ``T,C,H,W`` frame tensor; ``meta`` is accepted uniformly."""
        del meta
        if self.feature_extractor is not None:
            return score_frames(frames, self.feature_extractor)
        if self.model is None:
            if self.registry is None:
                from ..models import ModelRegistry

                self.registry = ModelRegistry(self.device, self.weights_dir)
            self.model = self.registry.clip_b32()
            self.device = self.registry.device
        return compute(
            frames,
            model=self.model,
            device=self.device,
            batch_size=self.batch_size,
        )


def score_features(features) -> float:
    """Score a CLIP feature sequence with VBench's ``/(n_frames - 1)``."""
    return consistency_score(features)


def score_frames(frames, feature_extractor) -> float:
    """Dependency-free adapter useful for tests and custom extractors."""
    return score_features(feature_extractor(frames))


def compute(frames, *, model, device, batch_size: int = 32) -> float:
    """Extract normalized CLIP ViT-B/32 features and score one video."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError(
            "background_consistency inference requires PyTorch"
        ) from exc

    from ..video_io import clip_transform

    images = clip_transform(frames)
    features = []
    with torch.inference_mode():
        for start in range(0, len(images), batch_size):
            output = model.encode_image(
                images[start : start + batch_size].to(device)
            )
            output = torch.nn.functional.normalize(output, dim=-1, p=2)
            features.extend(output.detach().cpu().tolist())
    return score_features(features)


__all__ = ["Metric", "compute", "score_features", "score_frames"]
