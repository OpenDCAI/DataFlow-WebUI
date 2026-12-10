"""
Run the one-shot pipeline over the Qwen-Image-Bench prompts.

Reads the bench jsonl (1,000 Chinese prompts), generates one image per prompt,
and writes outputs in the same layout as data/Qwen-Image-Bench/jsonls/, so the
result can be fed directly to data/Qwen-Image-Bench/judge.py or
eval/qwen-image-bench/multi_infer.sh:

  - images:  outputs/qwen-image-bench/images/<run_name>/{ID:06d}_{hash8}.png
  - rows:    outputs/qwen-image-bench/<run_name>.jsonl  ({ID, prompt, image_path})

Resume: rows already present in the output jsonl are skipped; each finished
row is appended immediately, so an interrupted run continues where it stopped.

Usage:
    python infer_qwen_image_bench.py --run-name PKU \
        --gen_url ... --mllm_url ... [--workers 4] [--no_skills]
"""

import argparse
import hashlib
import json
import os
import threading
from pathlib import Path
import sys

from tqdm import tqdm

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "frameworks" / "GEMS_Image"))

from pipeline.core import OneShotPipeline

INPUT_DEFAULT = "evaluation/data/qwen_image_bench_hf_v0518.jsonl"
OUTPUT_ROOT = "outputs/qwen-image-bench"


def load_jsonl(path):
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                records.append(json.loads(line))
    return records


def load_done_ids(output_path):
    """IDs already recorded in the output jsonl (resume support)."""
    done = set()
    if output_path.exists():
        with open(output_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        done.add(json.loads(line)["ID"])
                    except (json.JSONDecodeError, KeyError):
                        continue
    return done


def main():
    parser = argparse.ArgumentParser(description="One-shot pipeline inference on Qwen-Image-Bench")
    # Input / output
    parser.add_argument("--input", default=INPUT_DEFAULT, help="Bench jsonl with ID and prompt_cn")
    parser.add_argument("--run-name", default="PKU",
                        help="Name of this system; decides output paths, like a model name")
    parser.add_argument("--workers", type=int, default=1, help="Parallel runs (default: 1)")
    parser.add_argument("--retries", type=int, default=3, help="Retries per prompt on failure")
    parser.add_argument("--limit", type=int, default=None, help="Only run the first N prompts")
    # Pipeline args (same as infer.py)
    parser.add_argument("--gen_url", default=os.getenv("GEMS_IMAGE_BASE_URL", ""))
    parser.add_argument("--mllm_url", default=os.getenv("GEMS_MLLM_BASE_URL", ""))
    parser.add_argument("--gen_model", default=None)
    parser.add_argument("--mllm_model", default=None)
    parser.add_argument("--gen_api_key", default=None)
    parser.add_argument("--mllm_api_key", default=None)
    parser.add_argument("--no_skills", action="store_true",
                        help="Disable skill routing; generate directly from the raw prompt")
    args = parser.parse_args()

    root = REPO_ROOT
    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = root / input_path

    records = load_jsonl(input_path)
    if args.limit:
        records = records[:args.limit]

    output_path = root / OUTPUT_ROOT / f"{args.run_name}.jsonl"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image_dir = root / OUTPUT_ROOT / "images" / args.run_name
    image_dir.mkdir(parents=True, exist_ok=True)

    done_ids = load_done_ids(output_path)
    pending = [r for r in records if r["ID"] not in done_ids]
    print(f"Input: {len(records)} prompts | done: {len(done_ids)} | pending: {len(pending)}")
    print(f"Images: {image_dir}")
    print(f"Output: {output_path}")
    if not pending:
        print("Nothing to do.")
        return

    pipeline = OneShotPipeline(gen_url=args.gen_url, mllm_url=args.mllm_url,
                               gen_model=args.gen_model, mllm_model=args.mllm_model,
                               gen_api_key=args.gen_api_key, mllm_api_key=args.mllm_api_key,
                               use_skills=not args.no_skills)

    write_lock = threading.Lock()
    output_file = open(output_path, "a", encoding="utf-8")
    failures = []

    def run_one(record):
        row_id = record["ID"]
        prompt = record["prompt_cn"]
        for attempt in range(1, args.retries + 1):
            try:
                image_bytes = pipeline.run({"prompt": prompt})
                if not image_bytes:
                    raise ValueError("pipeline returned empty image")
                digest = hashlib.md5(image_bytes).hexdigest()[:8]
                image_path = image_dir / f"{int(row_id):06d}_{digest}.png"
                with open(image_path, "wb") as f:
                    f.write(image_bytes)
                row = {
                    "ID": row_id,
                    "prompt": prompt,
                    "image_path": str(image_path),
                }
                with write_lock:
                    output_file.write(json.dumps(row, ensure_ascii=False) + "\n")
                    output_file.flush()
                return True
            except Exception as e:
                print(f"[ID={row_id}] attempt {attempt}/{args.retries} failed: {e}")
        with write_lock:
            failures.append(row_id)
        return False

    try:
        if args.workers <= 1:
            for record in tqdm(pending, desc="Generating"):
                run_one(record)
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=args.workers) as executor:
                list(tqdm(
                    executor.map(run_one, pending),
                    total=len(pending), desc="Generating",
                ))
    finally:
        output_file.close()

    # Rewrite sorted by ID so the output mirrors the bench order.
    rows = load_jsonl(output_path)
    rows.sort(key=lambda r: int(r["ID"]))
    with open(output_path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"\nDone: {len(rows)} rows in {output_path}")
    if failures:
        print(f"Failed IDs ({len(failures)}): {failures}")
        print("Re-run the same command to retry them (done rows are skipped).")


if __name__ == "__main__":
    main()
