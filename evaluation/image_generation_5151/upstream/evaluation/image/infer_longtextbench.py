"""
Run the one-shot pipeline over the X-Omni LongText-Bench (textbench) prompts.

Reads the bench jsonl (160 Chinese/English prompts), generates REPEATS images
per prompt, and writes images in the flat layout expected by
X-Omni/textbench/eval.sh (SAMPLE_FOLDER):

  - images:  outputs/longtextbench/images/<run_name>/{prompt_id:04d}_{repeat}.png
  - rows:    outputs/longtextbench/<run_name>.jsonl  ({prompt_id, prompt, text, image_path})

Each prompt is sampled REPEATS times (official protocol: 4) to compute the
final Text Score. Point eval.sh's SAMPLE_FOLDER at
outputs/longtextbench/images/<run_name> and set MODE=zh (text_prompts_zh.jsonl)
or MODE=en (text_prompts.jsonl).

Resume: rows already present in the output jsonl are skipped; each finished
row is appended immediately, so an interrupted run continues where it stopped.

Usage:
    python infer_longtextbench.py --run-name PKU \
        --gen_url ... --mllm_url ... [--repeats 4] [--workers 4] [--no_skills]
"""

import argparse
import json
import os
import threading
from pathlib import Path
import sys

from tqdm import tqdm

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "frameworks" / "GEMS_Image"))

from pipeline.core import OneShotPipeline

INPUT_DEFAULT = "evaluation/data/text_prompts_zh.jsonl"
OUTPUT_ROOT = "outputs/longtextbench"


def load_jsonl(path):
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                records.append(json.loads(line))
    return records


def load_done_keys(output_path):
    """(prompt_id, repeat) pairs already recorded in the output jsonl (resume support)."""
    done = set()
    if output_path.exists():
        with open(output_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        row = json.loads(line)
                        done.add((int(row["prompt_id"]), int(row["repeat"])))
                    except (json.JSONDecodeError, KeyError, ValueError):
                        continue
    return done


def main():
    parser = argparse.ArgumentParser(description="One-shot pipeline inference on X-Omni LongText-Bench")
    # Input / output
    parser.add_argument("--input", default=INPUT_DEFAULT,
                        help="Bench jsonl with prompt_id and prompt (text_prompts_zh.jsonl / text_prompts.jsonl)")
    parser.add_argument("--run-name", default="PKU",
                        help="Name of this system; decides output paths, like a model name")
    parser.add_argument("--repeats", type=int, default=4,
                        help="Samples per prompt; official protocol uses 4")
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

    done_keys = load_done_keys(output_path)
    pending = [
        (record, repeat)
        for record in records
        for repeat in range(1, args.repeats + 1)
        if (int(record["prompt_id"]), repeat) not in done_keys
    ]
    total = len(records) * args.repeats
    print(f"Input: {len(records)} prompts x {args.repeats} repeats = {total} images | "
          f"done: {len(done_keys)} | pending: {len(pending)}")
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

    def run_one(item):
        record, repeat = item
        prompt_id = int(record["prompt_id"])
        prompt = record["prompt"]
        key = f"{prompt_id:04d}_{repeat}"
        for attempt in range(1, args.retries + 1):
            try:
                image_bytes = pipeline.run({"prompt": prompt})
                if not image_bytes:
                    raise ValueError("pipeline returned empty image")
                image_path = image_dir / f"{key}.png"
                with open(image_path, "wb") as f:
                    f.write(image_bytes)
                row = {
                    "prompt_id": prompt_id,
                    "repeat": repeat,
                    "prompt": prompt,
                    "text": record.get("text"),
                    "image_path": str(image_path),
                }
                with write_lock:
                    output_file.write(json.dumps(row, ensure_ascii=False) + "\n")
                    output_file.flush()
                return True
            except Exception as e:
                print(f"[{key}] attempt {attempt}/{args.retries} failed: {e}")
        with write_lock:
            failures.append(key)
        return False

    try:
        if args.workers <= 1:
            for item in tqdm(pending, desc="Generating"):
                run_one(item)
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=args.workers) as executor:
                list(tqdm(
                    executor.map(run_one, pending),
                    total=len(pending), desc="Generating",
                ))
    finally:
        output_file.close()

    # Rewrite sorted by (prompt_id, repeat) so the output mirrors the bench order.
    rows = load_jsonl(output_path)
    rows.sort(key=lambda r: (int(r["prompt_id"]), int(r["repeat"])))
    with open(output_path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"\nDone: {len(rows)} rows in {output_path}")
    if failures:
        print(f"Failed samples ({len(failures)}): {failures}")
        print("Re-run the same command to retry them (done samples are skipped).")


if __name__ == "__main__":
    main()
