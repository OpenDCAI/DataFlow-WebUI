"""Batch generation with SCOPE_Video on the shared video prompts."""

import argparse
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "frameworks" / "SCOPE_Video"))

from scope_vbench_common import (
    load_jsonl,
    prepare_codex_env,
    progress_iter,
    resolve_codex_bin,
    run_scope_video_case,
)

INPUT_DEFAULT = "evaluation/data/video_prompts_200.jsonl"
RUNS_ROOT_DEFAULT = "frameworks/SCOPE_Video/runs"
OUT_ROOT_DEFAULT = "outputs/vbench"


def main():
    parser = argparse.ArgumentParser(description="SCOPE_Video on VBench sample prompts")
    parser.add_argument("--input", default=INPUT_DEFAULT, help="Bench jsonl with id/prompt/category")
    parser.add_argument("--run-name", default="scope_video",
                        help="Model subdir name; decides --models value in run_vt.py")
    parser.add_argument("--runs-root", default=RUNS_ROOT_DEFAULT, help="Per-case codex run artifacts")
    parser.add_argument("--out-root", default=OUT_ROOT_DEFAULT,
                        help="Video collection root; run_vt.py's --video_dir points here")
    parser.add_argument("--workers", type=int, default=4, help="Parallel codex cases")
    parser.add_argument("--retries", type=int, default=2, help="Attempts per prompt on failure")
    parser.add_argument("--limit", type=int, default=None, help="Only run the first N prompts")
    # codex runner args (same as SCOPE's infer_qwen_image_bench.py)
    parser.add_argument("--codex-provider", default=os.getenv("SCOPE_CODEX_PROVIDER", ""),
                        help="Codex model_provider from ~/.codex/config.toml")
    parser.add_argument("--codex-model", default=None, help="Default: SCOPE_CODEX_MODEL from .env")
    parser.add_argument("--codex-bin", default="codex", help="Codex executable")
    parser.add_argument("--timeout-seconds", type=int, default=1800, help="Per-case codex timeout; 0 = none")
    parser.add_argument("--python", default=None, help="Python whose venv PATH is prepended for codex shells")
    parser.add_argument("--codex-sandbox", default="",
                        help="Optional --sandbox mode passed to codex exec; empty = use the codex config default")
    args = parser.parse_args()

    root = REPO_ROOT
    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = root / input_path

    records = load_jsonl(input_path)
    if args.limit:
        records = records[:args.limit]

    out_root = Path(args.out_root) if Path(args.out_root).is_absolute() else root / args.out_root
    video_dir = out_root / args.run_name
    video_dir.mkdir(parents=True, exist_ok=True)
    runs_root = Path(args.runs_root) if Path(args.runs_root).is_absolute() else root / args.runs_root
    log_path = out_root / f"{args.run_name}_meta.jsonl"

    todos = [r for r in records if not (video_dir / f"{r['id']}.mp4").exists()]
    print(f"Input: {len(records)} prompts | pending: {len(todos)} (existing mp4 skipped)")
    print(f"Videos: {video_dir}")
    print(f"Runs:   {runs_root / args.run_name}")
    print(f"Log:    {log_path}")
    if not todos:
        print("Nothing to do.")
        return

    codex_env = prepare_codex_env(python_bin=args.python)
    codex_model = args.codex_model or codex_env.get("SCOPE_CODEX_MODEL", "gpt-6-sol")
    codex_bin = resolve_codex_bin(args.codex_bin)
    print(f"codex: {codex_bin} | model: {codex_model} | provider: {args.codex_provider}")

    write_lock = threading.Lock()
    log_file = open(log_path, "a", encoding="utf-8")
    failures = []

    def run_one(rec):
        rec_id = rec["id"]
        for attempt in range(1, args.retries + 1):
            started = time.time()
            try:
                video_path = run_scope_video_case(
                    case_id=rec_id,
                    prompt=rec["prompt"],
                    run_dir=runs_root / args.run_name / rec_id,
                    codex_env=codex_env,
                    codex_bin=codex_bin,
                    model=codex_model,
                    provider=args.codex_provider,
                    timeout_seconds=args.timeout_seconds,
                    sandbox=args.codex_sandbox,
                )
                if video_path is None:
                    raise RuntimeError("codex case produced no video (see runs/ logs)")

                dest = video_dir / f"{rec_id}.mp4"
                tmp = dest.with_suffix(".part")
                shutil.copyfile(video_path, tmp)
                tmp.rename(dest)

                state_path = runs_root / args.run_name / rec_id / "state.json"
                final_prompt = ""
                stage_trace = []
                try:
                    state = json.loads(state_path.read_text(encoding="utf-8"))
                    final_prompt = state.get("final_prompt", "") or state.get("prompt", "")
                    stage_trace = state.get("stage_trace", [])
                except (OSError, json.JSONDecodeError):
                    pass

                row = {
                    "id": rec_id,
                    "category": rec.get("category"),
                    "prompt": rec["prompt"],
                    "final_prompt": final_prompt,
                    "stage_trace": stage_trace,
                    "video": str(dest),
                    "elapsed_s": round(time.time() - started, 1),
                }
                with write_lock:
                    log_file.write(json.dumps(row, ensure_ascii=False) + "\n")
                    log_file.flush()
                return True
            except Exception as e:
                print(f"\n[id={rec_id}] attempt {attempt}/{args.retries} failed: {e}", flush=True)
                time.sleep(5)
        with write_lock:
            failures.append(rec_id)
        return False

    try:
        if args.workers <= 1:
            for rec in progress_iter(todos, len(todos), "Generating"):
                run_one(rec)
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=args.workers) as executor:
                list(progress_iter(
                    list(executor.map(run_one, todos)),
                    total=len(todos), desc="Generating",
                ))
    finally:
        log_file.close()

    done = sum(1 for r in records if (video_dir / f"{r['id']}.mp4").exists())
    print(f"\nDone: {done}/{len(records)} videos in {video_dir}")
    if failures:
        print(f"Failed ids ({len(failures)}): {failures}")
        print("Re-run the same command to retry them (existing mp4 are skipped).")
        sys.exit(1)

    print("\nEvaluate with:")
    print("See evaluation/README.md for four-metric scoring.")


if __name__ == "__main__":
    main()
