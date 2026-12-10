"""Write per-run metrics without an LLM judge.

Upstream SCOPE judged each generated image here. The video fork is
single-shot and scored externally in batch by Sci-VBench VT, so this just
records the run summary the bench collector reads.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scope_video.workflow.stages import load_state


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Summarize a SCOPE_Video run directory.")
    parser.add_argument("--run-dir", required=True, help="Directory containing state.json.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    run_dir = Path(args.run_dir)
    state_path = run_dir / "state.json"
    if not state_path.exists():
        raise FileNotFoundError(f"Missing state file: {state_path}")

    state = load_state(state_path)
    metrics = {
        "case_success": bool(str(state.last_image_path).strip()),
        "video_path": str(state.last_image_path or ""),
        "final_prompt": state.final_prompt or state.prompt,
        "iterations": state.iteration,
        "stage_trace": list(state.stage_trace),
    }
    metrics_path = run_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
