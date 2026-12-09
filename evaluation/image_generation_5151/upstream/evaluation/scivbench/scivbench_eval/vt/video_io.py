"""Video loading and image transforms matching VBench's utility functions."""

from __future__ import annotations

from pathlib import Path


CLIP_MEAN = (0.48145466, 0.4578275, 0.40821073)
CLIP_STD = (0.26862954, 0.26130258, 0.27577711)
DINO_MEAN = (0.485, 0.456, 0.406)
DINO_STD = (0.229, 0.224, 0.225)


class VideoDependencyError(RuntimeError):
    """Raised when a runtime-only video dependency is unavailable."""


def _require_torch():
    try:
        import torch
    except ImportError as exc:
        raise VideoDependencyError(
            "VT inference requires PyTorch. Install a CUDA-compatible torch "
            "and torchvision build on the scoring machine."
        ) from exc
    return torch


def _require_torchvision_transforms():
    try:
        from torchvision import transforms
        from torchvision.transforms import InterpolationMode
    except ImportError as exc:
        raise VideoDependencyError(
            "VT transforms require torchvision. Install the torchvision build "
            "matching the installed PyTorch version."
        ) from exc
    return transforms, InterpolationMode


def load_video_with_fps(video_path):
    """Return ``(frames, fps)`` using VBench/decord semantics."""
    # Use a single reader here so the CLI does not open every video twice.
    path = Path(video_path)
    if path.suffix.lower() != ".mp4":
        raise ValueError(f"VT expects an .mp4 video, got: {path}")
    torch = _require_torch()
    try:
        import decord
        from decord import VideoReader
    except ImportError as exc:
        raise VideoDependencyError(
            "VT video loading requires decord. Install the VBench runtime "
            "dependencies (for example, `pip install vbench decord`)."
        ) from exc

    decord.bridge.set_bridge("native")
    reader = VideoReader(str(path), num_threads=1)
    if len(reader) == 0:
        raise ValueError(f"video contains no decodable frames: {path}")
    fps = float(reader.get_avg_fps())
    if fps <= 0:
        raise ValueError(f"video reports a non-positive frame rate: {path}")
    buffer = reader.get_batch(range(len(reader))).asnumpy().astype("uint8")
    frames = torch.from_numpy(buffer).permute(0, 3, 1, 2).float()
    return frames, fps


def clip_transform(images, size: int = 224):
    """VBench CLIP resize, center crop, scale, and normalization."""
    transforms, interpolation = _require_torchvision_transforms()
    transform = transforms.Compose(
        [
            transforms.Resize(
                size,
                interpolation=interpolation.BICUBIC,
                antialias=False,
            ),
            transforms.CenterCrop(size),
            transforms.Lambda(lambda value: value.float().div(255.0)),
            transforms.Normalize(CLIP_MEAN, CLIP_STD),
        ]
    )
    return transform(images)


def dino_transform(images, size: int = 224):
    """VBench DINO shorter-edge resize and ImageNet normalization."""
    transforms, _ = _require_torchvision_transforms()
    transform = transforms.Compose(
        [
            transforms.Resize(size=size, antialias=False),
            transforms.Lambda(lambda value: value.float().div(255.0)),
            transforms.Normalize(DINO_MEAN, DINO_STD),
        ]
    )
    return transform(images)


def musiq_transform(images, max_size: int = 512):
    """VBench ``longer`` MUSIQ preprocessing followed by ``/255``."""
    _, _, height, width = images.size()
    if max(height, width) > max_size:
        scale = max_size / max(height, width)
        transforms, _ = _require_torchvision_transforms()
        images = transforms.Resize(
            size=(int(scale * height), int(scale * width)),
            antialias=False,
        )(images)
    return images / 255.0


__all__ = [
    "CLIP_MEAN",
    "CLIP_STD",
    "DINO_MEAN",
    "DINO_STD",
    "VideoDependencyError",
    "clip_transform",
    "dino_transform",
    "load_video_with_fps",
    "musiq_transform",
]
