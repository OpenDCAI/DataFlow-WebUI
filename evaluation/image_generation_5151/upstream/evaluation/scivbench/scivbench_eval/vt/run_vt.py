"""Run the six VBench Video Quality metrics and Sci-VBench's composite VT.

Input layout::

    <video_dir>/<model_name>/<video_id>.mp4

Output layout::

    <output_dir>/<model_name>/<video_id>.json
    <output_dir>/<model_name>/aggregate.json
    <output_dir>/summary.json

Subset runs write all six metric keys, using ``null`` for metrics not computed
yet.  ``VT`` remains ``null`` until all six scores are available, so it is
never accidentally computed as a mean of a subset.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from . import METRIC_NAMES, composite_score
from .metrics import (
    aesthetic_quality,
    background_consistency,
    dynamic_degree,
    imaging_quality,
    motion_smoothness,
    subject_consistency,
)
from .models import (
    MissingVTAssetError,
    ModelRegistry,
    VTModelLoadError,
)
from .video_io import VideoDependencyError, load_video_with_fps
from .weights import WEIGHTS_ENV, resolve_weights_dir


METRIC_MODULES = {
    "subject_consistency": subject_consistency,
    "background_consistency": background_consistency,
    "motion_smoothness": motion_smoothness,
    "dynamic_degree": dynamic_degree,
    "aesthetic_quality": aesthetic_quality,
    "imaging_quality": imaging_quality,
}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Compute VBench-based Sci-VBench Vision Tools (VT) scores"
    )
    parser.add_argument(
        "--video_dir",
        required=True,
        help="Root containing <model>/<video_id>.mp4",
    )
    parser.add_argument(
        "--output_dir",
        required=True,
        help="Root directory for per-video VT JSON files",
    )
    parser.add_argument(
        "--models",
        default=None,
        help="Comma-separated model subdirectories (default: all)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum pending videos after deterministic sorting",
    )
    parser.add_argument(
        "--metrics",
        default=",".join(METRIC_NAMES),
        help="Comma-separated VT metrics (default: all six)",
    )
    parser.add_argument(
        "--device",
        default="cuda",
        help="PyTorch device (default: cuda; e.g. cuda:1 or cpu)",
    )
    parser.add_argument(
        "--batch-size",
        "--batch_size",
        dest="batch_size",
        type=int,
        default=32,
        help="Frame batch size for DINO, CLIP, and MUSIQ (default: 32)",
    )
    parser.add_argument(
        "--weights-dir",
        "--weights_dir",
        dest="weights_dir",
        default=None,
        help=(
            f"Checkpoint root (default: ${WEIGHTS_ENV}, "
            "$VBENCH_CACHE_DIR, or ~/.cache/vbench)"
        ),
    )
    return parser.parse_args(argv)


def _parse_csv(value: str, *, label: str) -> list[str]:
    values = [item.strip() for item in value.split(",") if item.strip()]
    if not values:
        raise SystemExit(f"[ERROR] --{label} must select at least one value")
    if len(values) != len(set(values)):
        raise SystemExit(f"[ERROR] --{label} contains duplicates")
    return values


def scan_videos(video_dir, models=None) -> list[tuple[str, str, str]]:
    """Scan flat or grouped model layouts recursively."""
    root = Path(video_dir)
    selected_models = set(models) if models is not None else None
    videos = []
    for video_file in sorted(root.rglob("*.mp4")):
        if not video_file.is_file() or video_file.name.startswith("."):
            continue
        model_name = video_file.parent.relative_to(root).as_posix() or root.name
        if selected_models is not None and model_name not in selected_models:
            continue
        videos.append((model_name, video_file.stem, str(video_file)))
    return videos


def get_result_path(output_dir, model_name: str, video_id: str) -> Path:
    return Path(output_dir) / model_name / f"{video_id}.json"


def _fsync_directory(directory: Path):
    """Best-effort directory sync so renames survive a machine crash."""
    try:
        directory_fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(directory_fd)
    except OSError:
        pass
    finally:
        os.close(directory_fd)


def _atomic_write_json(path: Path, value: dict):
    """Write JSON through a same-directory temporary file and atomic rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(value, temp_file, indent=2, ensure_ascii=False)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, path)
        temp_path = None
        _fsync_directory(path.parent)
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass


def _valid_metric_score(name: str, value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    value = float(value)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        return False
    if name == "dynamic_degree" and value not in (0.0, 1.0):
        return False
    return True


def _new_record(
    model_name: str,
    video_id: str,
    video_path: str,
) -> dict:
    record = {
        "model_name": model_name,
        "video_id": video_id,
        "video_path": video_path,
    }
    record.update({name: None for name in METRIC_NAMES})
    record["VT"] = None
    return record


def _read_record(
    output_dir,
    model_name: str,
    video_id: str,
    video_path: str,
    *,
    warn: bool,
) -> dict:
    """Load valid metric fields while discarding stale or malformed fields."""
    path = get_result_path(output_dir, model_name, video_id)
    record = _new_record(model_name, video_id, video_path)
    if not path.is_file():
        return record
    try:
        with open(path, "r", encoding="utf-8") as file:
            loaded = json.load(file)
        if not isinstance(loaded, dict):
            raise ValueError("top-level JSON value is not an object")
        if loaded.get("model_name") != model_name:
            raise ValueError("model_name does not match its output path")
        if loaded.get("video_id") != video_id:
            raise ValueError("video_id does not match its output path")
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        if warn:
            print(f"[WARN] Ignoring invalid result {path}: {exc}")
        return record

    for name in METRIC_NAMES:
        if _valid_metric_score(name, loaded.get(name)):
            record[name] = float(loaded[name])
    if all(_valid_metric_score(name, record.get(name)) for name in METRIC_NAMES):
        expected_vt = composite_score(record)
        loaded_vt = loaded.get("VT")
        if (
            _valid_metric_score("VT", loaded_vt)
            and math.isclose(
                float(loaded_vt),
                expected_vt,
                rel_tol=0.0,
                abs_tol=1e-12,
            )
        ):
            record["VT"] = float(loaded_vt)
    return record


def _refresh_composite(record: dict):
    if all(_valid_metric_score(name, record.get(name)) for name in METRIC_NAMES):
        record["VT"] = composite_score(record)
    else:
        record["VT"] = None


def _record_has_metrics(record: dict, metrics: list[str]) -> bool:
    if not all(_valid_metric_score(name, record.get(name)) for name in metrics):
        return False
    if all(_valid_metric_score(name, record.get(name)) for name in METRIC_NAMES):
        if not _valid_metric_score("VT", record.get("VT")):
            return False
        return math.isclose(
            float(record["VT"]),
            composite_score(record),
            rel_tol=0.0,
            abs_tol=1e-12,
        )
    return True


def _compute_metric(
    name: str,
    frames,
    fps: float,
    registry: ModelRegistry,
    batch_size: int,
) -> float:
    try:
        metric_module = METRIC_MODULES[name]
    except KeyError as exc:
        raise KeyError(f"unknown VT metric: {name}") from exc
    scorer = metric_module.Metric(
        registry=registry,
        batch_size=batch_size,
    )
    return scorer.score(frames, {"fps": fps})


def _mean_or_none(values):
    values = list(values)
    if not values:
        return None
    return math.fsum(values) / len(values)


def write_aggregates(output_dir, videos) -> dict:
    """Atomically write per-model and root summaries from valid result files."""
    by_model = defaultdict(list)
    for model_name, video_id, video_path in videos:
        by_model[model_name].append(
            _read_record(
                output_dir,
                model_name,
                video_id,
                video_path,
                warn=False,
            )
        )

    aggregates = {}
    for model_name, records in sorted(by_model.items()):
        counts = {}
        aggregate = {
            "model_name": model_name,
            "num_videos": len(records),
            "num_complete": sum(
                record["VT"] is not None for record in records
            ),
        }
        for name in (*METRIC_NAMES, "VT"):
            values = [
                float(record[name])
                for record in records
                if record.get(name) is not None
                and (
                    name == "VT"
                    or _valid_metric_score(name, record.get(name))
                )
            ]
            aggregate[name] = _mean_or_none(values)
            counts[name] = len(values)
        aggregate["score_counts"] = counts
        _atomic_write_json(
            Path(output_dir) / model_name / "aggregate.json",
            aggregate,
        )
        aggregates[model_name] = aggregate

    summary = {
        "num_models": len(aggregates),
        "num_videos": len(videos),
        "models": aggregates,
    }
    _atomic_write_json(Path(output_dir) / "summary.json", summary)
    return aggregates


def main(argv=None):
    args = parse_args(argv)
    metrics = _parse_csv(args.metrics, label="metrics")
    unsupported = [name for name in metrics if name not in METRIC_NAMES]
    if unsupported:
        raise SystemExit(
            "[ERROR] Unsupported metric(s): " + ", ".join(unsupported)
        )
    selected_models = (
        _parse_csv(args.models, label="models")
        if args.models is not None
        else None
    )
    if args.limit is not None and args.limit < 0:
        raise SystemExit("[ERROR] --limit must be zero or greater")
    if args.batch_size < 1:
        raise SystemExit("[ERROR] --batch-size must be at least 1")

    video_dir = Path(args.video_dir)
    if not video_dir.is_dir():
        raise SystemExit(
            f"[ERROR] --video_dir is not an existing directory: {video_dir}"
        )

    weights_dir = resolve_weights_dir(args.weights_dir)
    print(f"[INFO] Video directory: {video_dir}")
    print(f"[INFO] Output directory: {args.output_dir}")
    print(f"[INFO] Metrics: {metrics}")
    print(f"[INFO] Device: {args.device}")
    print(f"[INFO] Batch size: {args.batch_size}")
    print(f"[INFO] Weights directory: {weights_dir}")

    videos = scan_videos(video_dir, selected_models)
    model_count = len({model_name for model_name, _, _ in videos})
    print(f"[INFO] Found {len(videos)} videos across {model_count} models")
    if not videos:
        print("[WARN] No .mp4 videos found. Exiting.")
        return

    pending = []
    completed = 0
    for task in videos:
        record = _read_record(args.output_dir, *task, warn=True)
        if _record_has_metrics(record, metrics):
            completed += 1
        else:
            pending.append(task)
    pending.sort(key=lambda task: (task[0], task[1], task[2]))
    pending_before_limit = len(pending)
    if args.limit is not None:
        pending = pending[: args.limit]

    print(f"[INFO] Already complete for selected metrics: {completed}")
    print(
        f"[INFO] Pending videos: {len(pending)}"
        + (
            f" (limited from {pending_before_limit})"
            if len(pending) != pending_before_limit
            else ""
        )
    )

    registry = ModelRegistry(args.device, weights_dir)
    processed = 0
    failed = 0
    started = time.monotonic()
    try:
        for index, (model_name, video_id, video_path) in enumerate(pending, 1):
            result_path = get_result_path(args.output_dir, model_name, video_id)
            record = _read_record(
                args.output_dir,
                model_name,
                video_id,
                video_path,
                warn=True,
            )
            missing = [
                name
                for name in metrics
                if not _valid_metric_score(name, record.get(name))
            ]
            print(
                f"[{index}/{len(pending)}] {model_name}/{video_id}: "
                f"{', '.join(missing) if missing else 'repair composite VT'}"
            )
            try:
                if not missing:
                    _refresh_composite(record)
                    _atomic_write_json(result_path, record)
                    processed += 1
                    print(f"  [OK] VT={record['VT']:.6f} (repaired)")
                    continue
                frames, fps = load_video_with_fps(video_path)
                for name in missing:
                    metric_started = time.monotonic()
                    score = float(
                        _compute_metric(
                            name,
                            frames,
                            fps,
                            registry,
                            args.batch_size,
                        )
                    )
                    if not _valid_metric_score(name, score):
                        raise ValueError(
                            f"{name} produced an invalid [0,1] score: {score!r}"
                        )
                    record[name] = score
                    _refresh_composite(record)
                    _atomic_write_json(result_path, record)
                    elapsed = time.monotonic() - metric_started
                    print(f"  [OK] {name}={score:.6f} ({elapsed:.1f}s)")
                processed += 1
            except (
                MissingVTAssetError,
                VTModelLoadError,
                VideoDependencyError,
            ) as exc:
                raise SystemExit(f"[ERROR] {exc}") from exc
            except Exception as exc:
                failed += 1
                print(f"  [ERROR] {model_name}/{video_id}: {exc}")
    except KeyboardInterrupt:
        print("\n[INTERRUPT] Ctrl-C received; completed metric writes are safe.")
        write_aggregates(args.output_dir, videos)
        raise SystemExit(130)

    aggregates = write_aggregates(args.output_dir, videos)
    complete_videos = sum(
        aggregate["num_complete"] for aggregate in aggregates.values()
    )
    elapsed = time.monotonic() - started
    print(
        f"[DONE] Processed {processed} video(s) with {failed} error(s) in "
        f"{elapsed:.1f}s. {complete_videos}/{len(videos)} videos have all six "
        "metrics and a composite VT score."
    )
    for model_name, aggregate in aggregates.items():
        vt_value = aggregate["VT"]
        rendered = "n/a" if vt_value is None else f"{vt_value:.6f}"
        print(
            f"[SUMMARY] {model_name}: VT={rendered} "
            f"({aggregate['num_complete']}/{aggregate['num_videos']} complete)"
        )
    if pending_before_limit == 0:
        print("[INFO] All selected metric results already existed; nothing to do.")
    elif not pending:
        print("[INFO] No pending videos selected by --limit; nothing to do.")

    # Per-video failures must not look like success to the caller: a partially
    # scored tree is resumable, but only if whoever launched the run finds out.
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
