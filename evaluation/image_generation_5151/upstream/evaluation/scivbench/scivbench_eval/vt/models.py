"""Lazy, process-wide model loaders for the six VT metrics."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from .weights import (
    MissingVTAssetError,
    require_checkpoint,
    require_dino_repository,
    resolve_weights_dir,
)


class VTModelLoadError(RuntimeError):
    """A VT architecture dependency or checkpoint could not be loaded."""


def _require_torch():
    try:
        import torch
    except ImportError as exc:
        raise VTModelLoadError(
            "VT inference requires PyTorch. Install a CUDA-enabled PyTorch "
            "build on the scoring host."
        ) from exc
    return torch


def _torch_load(torch, path, *, weights_only=False):
    """Use explicit torch>=2.6 behavior while remaining compatible with 2.0."""
    try:
        return torch.load(path, map_location="cpu", weights_only=weights_only)
    except TypeError:
        return torch.load(path, map_location="cpu")


def _cache_key(device, weights_dir) -> tuple[str, str]:
    return str(device), str(resolve_weights_dir(weights_dir).resolve())


@lru_cache(maxsize=None)
def _load_dino(device: str, weights_root: str):
    checkpoint = require_checkpoint("dino_vitb16", weights_root)
    repository = require_dino_repository(weights_root)
    torch = _require_torch()
    try:
        model = torch.hub.load(
            str(repository),
            "dino_vitb16",
            source="local",
            pretrained=False,
        )
        state = _torch_load(torch, checkpoint, weights_only=True)
        model.load_state_dict(state, strict=True)
    except Exception as exc:
        raise VTModelLoadError(
            f"Failed to construct DINO ViT-B/16 from {repository} with "
            f"{checkpoint}: {exc}"
        ) from exc
    return model.to(device).eval()


def load_dino(device="cuda", weights_dir=None):
    """Load DINO ViT-B/16 once for subject consistency."""
    return _load_dino(*_cache_key(device, weights_dir))


@lru_cache(maxsize=None)
def _load_clip(variant: str, device: str, weights_root: str):
    checkpoint_key = {
        "ViT-B/32": "clip_vit_b32",
        "ViT-L/14": "clip_vit_l14",
    }[variant]
    checkpoint = require_checkpoint(checkpoint_key, weights_root)
    _require_torch()
    try:
        import clip
    except ImportError as exc:
        raise VTModelLoadError(
            "CLIP metrics require the `openai-clip` package. Install the "
            "VBench runtime dependencies (`pip install vbench`)."
        ) from exc
    try:
        model, _ = clip.load(str(checkpoint), device=device)
    except Exception as exc:
        raise VTModelLoadError(
            f"Failed to load {variant} from {checkpoint}: {exc}"
        ) from exc
    return model.eval()


def load_clip_b32(device="cuda", weights_dir=None):
    """Load OpenAI CLIP ViT-B/32 once for background consistency."""
    device_key, weights_key = _cache_key(device, weights_dir)
    return _load_clip("ViT-B/32", device_key, weights_key)


def load_clip_l14(device="cuda", weights_dir=None):
    """Load OpenAI CLIP ViT-L/14 once for aesthetic quality."""
    device_key, weights_key = _cache_key(device, weights_dir)
    return _load_clip("ViT-L/14", device_key, weights_key)


@lru_cache(maxsize=None)
def _load_aesthetic_head(device: str, weights_root: str):
    checkpoint = require_checkpoint("laion_aesthetic", weights_root)
    torch = _require_torch()
    model = torch.nn.Linear(768, 1)
    state = _torch_load(torch, checkpoint, weights_only=True)
    try:
        model.load_state_dict(state)
    except Exception as exc:
        raise VTModelLoadError(
            f"Failed to load the LAION aesthetic linear head from "
            f"{checkpoint}: {exc}"
        ) from exc
    return model.to(device).eval()


def load_aesthetic_head(device="cuda", weights_dir=None):
    """Load the ``nn.Linear(768, 1)`` LAION aesthetic head once."""
    return _load_aesthetic_head(*_cache_key(device, weights_dir))


def _vbench_package_root() -> Path:
    try:
        import vbench
    except ImportError as exc:
        raise VTModelLoadError(
            "AMT-S and RAFT require the official `vbench` package for their "
            "architecture code. Install it with `pip install vbench`."
        ) from exc
    return Path(vbench.__file__).resolve().parent


@lru_cache(maxsize=None)
def _load_amt_s(device: str, weights_root: str):
    checkpoint = require_checkpoint("amt_s", weights_root)
    torch = _require_torch()
    config_path = (
        _vbench_package_root()
        / "third_party"
        / "amt"
        / "cfgs"
        / "AMT-S.yaml"
    )
    if not config_path.is_file():
        raise VTModelLoadError(
            f"The installed vbench package is missing AMT-S.yaml at "
            f"{config_path}. Install the official Vchitect/VBench package."
        )
    try:
        from omegaconf import OmegaConf
        from vbench.third_party.amt.utils.build_utils import build_from_cfg

        network_config = OmegaConf.load(config_path).network
        model = build_from_cfg(network_config)
        state = _torch_load(torch, checkpoint, weights_only=False)
        model.load_state_dict(state["state_dict"])
    except Exception as exc:
        raise VTModelLoadError(
            f"Failed to load AMT-S using {config_path} and {checkpoint}: {exc}"
        ) from exc
    return model.to(device).eval()


def load_amt_s(device="cuda", weights_dir=None):
    """Load AMT-S once for motion smoothness."""
    return _load_amt_s(*_cache_key(device, weights_dir))


@lru_cache(maxsize=None)
def _load_raft(device: str, weights_root: str):
    checkpoint = require_checkpoint("raft_things", weights_root)
    torch = _require_torch()
    _vbench_package_root()
    try:
        from vbench.third_party.RAFT.core.raft import RAFT

        class RAFTArgs(dict):
            """Mapping with attribute access, as expected by official RAFT."""

            __getattr__ = dict.__getitem__
            __setattr__ = dict.__setitem__

        args = RAFTArgs(
            model=str(checkpoint),
            small=False,
            mixed_precision=False,
            alternate_corr=False,
            dropout=0,
        )
        model = RAFT(args)
        state = _torch_load(torch, checkpoint, weights_only=True)
        state = {
            key.removeprefix("module."): value
            for key, value in state.items()
        }
        model.load_state_dict(state)
    except Exception as exc:
        raise VTModelLoadError(
            f"Failed to load RAFT from {checkpoint}: {exc}"
        ) from exc
    return model.to(device).eval()


def load_raft(device="cuda", weights_dir=None):
    """Load RAFT (FlyingThings weights) once for dynamic degree."""
    return _load_raft(*_cache_key(device, weights_dir))


@lru_cache(maxsize=None)
def _load_musiq(device: str, weights_root: str):
    checkpoint = require_checkpoint("musiq_spaq", weights_root)
    _require_torch()
    try:
        from pyiqa.archs.musiq_arch import MUSIQ

        model = MUSIQ(pretrained_model_path=str(checkpoint))
    except ImportError as exc:
        raise VTModelLoadError(
            "imaging_quality requires IQA-PyTorch (`pyiqa`). Install the "
            "VBench runtime dependencies (`pip install vbench`)."
        ) from exc
    except Exception as exc:
        raise VTModelLoadError(
            f"Failed to load MUSIQ(SPAQ) from {checkpoint}: {exc}"
        ) from exc
    model = model.to(device)
    model.eval()
    return model


def load_musiq(device="cuda", weights_dir=None):
    """Load MUSIQ with SPAQ weights once for imaging quality."""
    return _load_musiq(*_cache_key(device, weights_dir))


class ModelRegistry:
    """Small lazy facade used by metric modules and the CLI."""

    def __init__(self, device="cuda", weights_dir=None):
        self.device = str(device)
        self.weights_dir = resolve_weights_dir(weights_dir)

    def dino(self):
        return load_dino(self.device, self.weights_dir)

    def clip_b32(self):
        return load_clip_b32(self.device, self.weights_dir)

    def clip_l14(self):
        return load_clip_l14(self.device, self.weights_dir)

    def aesthetic_head(self):
        return load_aesthetic_head(self.device, self.weights_dir)

    def amt_s(self):
        return load_amt_s(self.device, self.weights_dir)

    def raft(self):
        return load_raft(self.device, self.weights_dir)

    def musiq(self):
        return load_musiq(self.device, self.weights_dir)


__all__ = [
    "MissingVTAssetError",
    "ModelRegistry",
    "VTModelLoadError",
    "load_aesthetic_head",
    "load_amt_s",
    "load_clip_b32",
    "load_clip_l14",
    "load_dino",
    "load_musiq",
    "load_raft",
]
