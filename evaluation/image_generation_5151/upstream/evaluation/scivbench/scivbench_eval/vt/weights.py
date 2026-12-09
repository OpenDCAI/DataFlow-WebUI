"""Local checkpoint manifest and actionable setup checks for VT.

This module deliberately never downloads weights.  It records the official
upstream locations and reports exact local destinations so production runs are
explicit and reproducible.
"""

from __future__ import annotations

import argparse
import os
import shlex
from dataclasses import dataclass
from pathlib import Path


DEFAULT_CACHE_SUBDIR = ".cache/vbench"
WEIGHTS_ENV = "SCIVBENCH_VT_WEIGHTS_DIR"


@dataclass(frozen=True)
class Checkpoint:
    key: str
    relative_path: str
    url: str
    metrics: tuple[str, ...]
    note: str


CHECKPOINTS = {
    checkpoint.key: checkpoint
    for checkpoint in (
        Checkpoint(
            key="dino_vitb16",
            relative_path="dino_model/dino_vitbase16_pretrain.pth",
            url=(
                "https://dl.fbaipublicfiles.com/dino/"
                "dino_vitbase16_pretrain/dino_vitbase16_pretrain.pth"
            ),
            metrics=("subject_consistency",),
            note="Facebook Research DINO ViT-B/16 pretraining checkpoint.",
        ),
        Checkpoint(
            key="clip_vit_b32",
            relative_path="clip_model/ViT-B-32.pt",
            url=(
                "https://openaipublic.azureedge.net/clip/models/"
                "40d365715913c9da98579312b702a82c18be219cc2a73407c4526f58e"
                "ba950af/ViT-B-32.pt"
            ),
            metrics=("background_consistency",),
            note="OpenAI CLIP ViT-B/32 checkpoint used by VBench.",
        ),
        Checkpoint(
            key="clip_vit_l14",
            relative_path="clip_model/ViT-L-14.pt",
            url=(
                "https://openaipublic.azureedge.net/clip/models/"
                "b8cca3fd41ae0c99ba7e8951adf17d267cdb84cd88be6f7c2e0eca17"
                "37a03836/ViT-L-14.pt"
            ),
            metrics=("aesthetic_quality",),
            note="OpenAI CLIP ViT-L/14 checkpoint used by VBench.",
        ),
        Checkpoint(
            key="laion_aesthetic",
            relative_path=(
                "aesthetic_model/emb_reader/"
                "sa_0_4_vit_l_14_linear.pth"
            ),
            url=(
                "https://raw.githubusercontent.com/LAION-AI/"
                "aesthetic-predictor/main/sa_0_4_vit_l_14_linear.pth"
            ),
            metrics=("aesthetic_quality",),
            note="LAION aesthetic predictor linear head for CLIP ViT-L/14.",
        ),
        Checkpoint(
            key="amt_s",
            relative_path="amt_model/amt-s.pth",
            url="https://huggingface.co/lalala125/AMT/resolve/main/amt-s.pth",
            metrics=("motion_smoothness",),
            note="AMT-S midpoint frame-interpolation checkpoint.",
        ),
        Checkpoint(
            key="raft_things",
            relative_path="raft_model/models/raft-things.pth",
            url="https://dl.dropboxusercontent.com/s/4j4z58wuv8o0mfz/models.zip",
            metrics=("dynamic_degree",),
            note=(
                "RAFT FlyingThings checkpoint. The upstream URL is an archive; "
                "extract models/raft-things.pth under raft_model/."
            ),
        ),
        Checkpoint(
            key="musiq_spaq",
            relative_path="pyiqa_model/musiq_spaq_ckpt-358bb6af.pth",
            url=(
                "https://github.com/chaofengc/IQA-PyTorch/releases/download/"
                "v0.1-weights/musiq_spaq_ckpt-358bb6af.pth"
            ),
            metrics=("imaging_quality",),
            note="IQA-PyTorch MUSIQ checkpoint trained on SPAQ.",
        ),
    )
}

DINO_REPOSITORY_RELATIVE_PATH = "dino_model/facebookresearch_dino_main"
DINO_REPOSITORY_URL = "https://github.com/facebookresearch/dino"


class MissingVTAssetError(FileNotFoundError):
    """A required local checkpoint or model source tree is missing."""


def default_weights_dir() -> Path:
    """Resolve the explicit Sci-VBench override, VBench cache, or default."""
    configured = os.environ.get(WEIGHTS_ENV) or os.environ.get("VBENCH_CACHE_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / DEFAULT_CACHE_SUBDIR


def resolve_weights_dir(weights_dir=None) -> Path:
    return (
        Path(weights_dir).expanduser()
        if weights_dir is not None
        else default_weights_dir()
    )


def checkpoint_path(key: str, weights_dir=None) -> Path:
    try:
        checkpoint = CHECKPOINTS[key]
    except KeyError as exc:
        raise KeyError(f"unknown VT checkpoint: {key}") from exc
    return resolve_weights_dir(weights_dir) / checkpoint.relative_path


def download_instruction(key: str, weights_dir=None) -> str:
    return f"Run: {download_command(key, weights_dir)}"


def download_command(key: str, weights_dir=None) -> str:
    """Return an exact shell command without executing or downloading it."""
    checkpoint = CHECKPOINTS[key]
    destination = checkpoint_path(key, weights_dir).resolve()
    parent = destination.parent
    if key == "raft_things":
        archive = (
            resolve_weights_dir(weights_dir).resolve()
            / "raft_model"
            / "models.zip"
        )
        return (
            f"mkdir -p {shlex.quote(str(archive.parent))} && "
            f"curl -fL {shlex.quote(checkpoint.url)} "
            f"-o {shlex.quote(str(archive))} && "
            f"unzip -o {shlex.quote(str(archive))} "
            f"-d {shlex.quote(str(archive.parent))}"
        )
    return (
        f"mkdir -p {shlex.quote(str(parent))} && "
        f"curl -fL {shlex.quote(checkpoint.url)} "
        f"-o {shlex.quote(str(destination))}"
    )


def require_checkpoint(key: str, weights_dir=None) -> Path:
    path = checkpoint_path(key, weights_dir)
    if not path.is_file():
        raise MissingVTAssetError(
            f"Missing VT checkpoint for {', '.join(CHECKPOINTS[key].metrics)}: "
            f"{path}. {download_instruction(key, weights_dir)} "
            f"See docs/VT_WEIGHTS.md."
        )
    return path


def dino_repository_path(weights_dir=None) -> Path:
    return resolve_weights_dir(weights_dir) / DINO_REPOSITORY_RELATIVE_PATH


def require_dino_repository(weights_dir=None) -> Path:
    path = dino_repository_path(weights_dir)
    if not path.is_dir() or not (path / "hubconf.py").is_file():
        raise MissingVTAssetError(
            f"Missing local DINO source tree: {path}. Clone "
            f"{DINO_REPOSITORY_URL} into that directory; its hubconf.py is "
            "needed to construct dino_vitb16. Run: "
            f"{dino_repository_command(weights_dir)}. "
            "See docs/VT_WEIGHTS.md."
        )
    return path


def dino_repository_command(weights_dir=None) -> str:
    """Return the exact command for fetching DINO's architecture source."""
    destination = dino_repository_path(weights_dir).resolve()
    return (
        f"mkdir -p {shlex.quote(str(destination.parent))} && "
        f"git clone {shlex.quote(DINO_REPOSITORY_URL)} "
        f"{shlex.quote(str(destination))}"
    )


def check_assets(weights_dir=None) -> dict[str, bool]:
    """Return local presence for every checkpoint plus the DINO source tree."""
    status = {
        key: checkpoint_path(key, weights_dir).is_file()
        for key in CHECKPOINTS
    }
    repository = dino_repository_path(weights_dir)
    status["dino_repository"] = (
        repository.is_dir() and (repository / "hubconf.py").is_file()
    )
    return status


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Show/check the local Sci-VBench VT checkpoint manifest"
    )
    parser.add_argument(
        "--weights-dir",
        default=None,
        help=(
            f"Checkpoint root (default: ${WEIGHTS_ENV}, $VBENCH_CACHE_DIR, "
            f"or ~/{DEFAULT_CACHE_SUBDIR})"
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit nonzero if any checkpoint/source asset is absent",
    )
    parser.add_argument(
        "--commands",
        action="store_true",
        help="Print exact shell download commands for missing assets",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    root = resolve_weights_dir(args.weights_dir)
    status = check_assets(root)
    print(f"VT weights directory: {root}")
    for key, checkpoint in CHECKPOINTS.items():
        marker = "OK" if status[key] else "MISSING"
        print(f"[{marker}] {key}: {checkpoint_path(key, root)}")
        if not status[key]:
            print(f"  {download_instruction(key, root)}")
    repository = dino_repository_path(root)
    marker = "OK" if status["dino_repository"] else "MISSING"
    print(f"[{marker}] dino_repository: {repository}")
    if not status["dino_repository"]:
        print(f"  Run: {dino_repository_command(root)}")
    if args.commands:
        print("\nMissing-asset commands:")
        for key in CHECKPOINTS:
            if not status[key]:
                print(download_command(key, root))
        if not status["dino_repository"]:
            print(dino_repository_command(root))
    if args.check and not all(status.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
