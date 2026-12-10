"""Batch generation with GEMS_Video on the shared video prompts."""

import argparse
import json
import sys
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "frameworks" / "GEMS_Video"))

from tqdm import tqdm

from agent.GEMS import GEMSVideo

INPUT_DEFAULT = "evaluation/data/video_prompts_200.jsonl"
OUT_ROOT_DEFAULT = "outputs/vbench"


def load_jsonl(path):
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                records.append(json.loads(line))
    return records


def main():
    parser = argparse.ArgumentParser(description="GEMSVideo on VBench sample prompts")
    parser.add_argument("--input", default=INPUT_DEFAULT, help="Bench jsonl with id/prompt/category")
    parser.add_argument("--run-name", default="gems_video",
                        help="Model subdir name; decides --models value in run_vt.py")
    parser.add_argument("--out-root", default=OUT_ROOT_DEFAULT,
                        help="Root dir; run_vt.py's --video_dir points here")
    parser.add_argument("--workers", type=int, default=4, help="Parallel agent runs")
    parser.add_argument("--retries", type=int, default=2,
                        help="Attempts per prompt on transient errors")
    parser.add_argument("--limit", type=int, default=None, help="Only run the first N prompts")
    parser.add_argument("--resolution", default=None,
                        help="Override resolution (default: 480p, matches seedance baseline)")
    parser.add_argument("--duration", type=int, default=None,
                        help="Override duration in seconds (default: 5, matches baseline)")
    args = parser.parse_args()

    root = REPO_ROOT
    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = root / input_path

    records = load_jsonl(input_path)
    if args.limit:
        records = records[:args.limit]

    out_dir = Path(args.out_root) if Path(args.out_root).is_absolute() else root / args.out_root
    video_dir = out_dir / args.run_name
    video_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / f"{args.run_name}_meta.jsonl"

    todos = [r for r in records if not (video_dir / f"{r['id']}.mp4").exists()]
    print(f"Input: {len(records)} prompts | pending: {len(todos)} (existing mp4 skipped)")
    print(f"Videos: {video_dir}")
    print(f"Log:    {log_path}")
    if not todos:
        print("Nothing to do.")
        return

    agent = GEMSVideo(video_resolution=args.resolution, video_duration=args.duration)

    write_lock = threading.Lock()
    log_file = open(log_path, "a", encoding="utf-8")
    failures = []

    def run_one(rec):
        rec_id = rec["id"]
        for attempt in range(1, args.retries + 1):
            started = time.time()
            try:
                result = agent.run({"prompt": rec["prompt"]})
                video_bytes = result.pop("video_bytes")
                if not video_bytes:
                    raise ValueError("agent returned empty video")

                tmp = video_dir / f"{rec_id}.part"
                with open(tmp, "wb") as f:
                    f.write(video_bytes)
                tmp.rename(video_dir / f"{rec_id}.mp4")

                row = {
                    "id": rec_id,
                    "category": rec.get("category"),
                    "prompt": rec["prompt"],
                    "final_prompt": result["final_prompt"],
                    "skill_id": result["skill_id"],
                    "requirements": result["requirements"],
                    "video": str(video_dir / f"{rec_id}.mp4"),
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
            failures.append((rec_id, rec["prompt"]))
        return False

    try:
        if args.workers <= 1:
            for rec in tqdm(todos, desc="Generating"):
                run_one(rec)
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=args.workers) as executor:
                list(tqdm(executor.map(run_one, todos), total=len(todos), desc="Generating"))
    finally:
        log_file.close()

    done = sum(1 for r in records if (video_dir / f"{r['id']}.mp4").exists())
    print(f"\nDone: {done}/{len(records)} videos in {video_dir}")
    if failures:
        print(f"Failed ids ({len(failures)}): {[f[0] for f in failures]}")
        print("Re-run the same command to retry them (existing mp4 are skipped).")
        sys.exit(1)

    print("\nEvaluate with:")
    print("See evaluation/README.md for four-metric scoring.")


if __name__ == "__main__":
    main()
