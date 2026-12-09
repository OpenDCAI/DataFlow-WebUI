"""
Run a plain gen model (no pipeline / no MLLM) over the X-Omni LongText-Bench prompts.

Same output layout as infer_longtextbench.py, so the images can be fed directly
to X-Omni/textbench/eval.sh (SAMPLE_FOLDER):

  - images:  outputs/longtextbench/images/<run_name>/{prompt_id:04d}_{repeat}.png
  - rows:    outputs/longtextbench/<run_name>.jsonl  ({prompt_id, prompt, text, image_path})

Only gen-model params are needed (no mllm / agent). Two gen_url styles are
supported, mirroring agent/base_agent.py:
  - OpenAI-compatible /v1 endpoint -> images.generate(model, prompt, size)
  - anything else (e.g. local FastAPI /generate)   -> POST ?prompt=..., image bytes

Resume: rows already present in the output jsonl are skipped; each finished
row is appended immediately, so an interrupted run continues where it stopped.

Usage:
    python infer_longtextbench_noagent.py --run-name <model_name> \
        --gen_url ... [--gen_model ...] [--size 1024x1024] [--repeats 4] [--workers 4]
"""

import argparse
import base64
import json
import os
import threading
from pathlib import Path
import sys

import requests
from openai import OpenAI
from tqdm import tqdm

REPO_ROOT = Path(__file__).resolve().parents[2]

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


def make_generator(args):
    """Return a prompt -> image bytes function, mirroring BaseAgent.generate."""
    if args.gen_url and not args.gen_url.rstrip("/").endswith("/generate"):
        client = OpenAI(api_key=args.gen_api_key, base_url=args.gen_url)

        def generate(prompt):
            result = client.images.generate(
                model=args.gen_model, prompt=prompt, size=args.size, n=1
            )
            item = result.data[0]
            if getattr(item, "url", None):
                resp = requests.get(item.url, timeout=600)
                resp.raise_for_status()
                return resp.content
            if getattr(item, "b64_json", None):
                return base64.b64decode(item.b64_json)
            raise Exception("Image API returned neither url nor b64_json")
        return generate

    if not args.gen_url:
        raise ValueError("gen_url is required")

    def generate(prompt):
        response = requests.post(args.gen_url, params={"prompt": prompt}, timeout=600)
        if response.status_code == 200:
            return response.content
        raise Exception(f"API Error: {response.status_code} - {response.text}")
    return generate


def main():
    parser = argparse.ArgumentParser(description="Plain gen-model inference on X-Omni LongText-Bench")
    # Input / output
    parser.add_argument("--input", default=INPUT_DEFAULT,
                        help="Bench jsonl with prompt_id and prompt (text_prompts_zh.jsonl / text_prompts.jsonl)")
    parser.add_argument("--run-name", default="noagent",
                        help="Name of this system; decides output paths, like a model name")
    parser.add_argument("--repeats", type=int, default=4,
                        help="Samples per prompt; official protocol uses 4")
    parser.add_argument("--workers", type=int, default=1, help="Parallel requests (default: 1)")
    parser.add_argument("--retries", type=int, default=3, help="Retries per prompt on failure")
    parser.add_argument("--limit", type=int, default=None, help="Only run the first N prompts")
    # Gen model params (same as the gen side of infer.py)
    parser.add_argument("--gen_url", default=os.getenv("GEMS_IMAGE_BASE_URL", ""))
    parser.add_argument("--gen_model", default=os.getenv("GEMS_IMAGE_MODEL", "gpt-image-1k"))
    parser.add_argument("--gen_api_key", default=os.getenv("GEMS_IMAGE_API_KEY", "none"))
    parser.add_argument("--size", default="1024x1024",
                        help="Image size, only used by OpenAI-compatible endpoints")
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

    generate = make_generator(args)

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
                image_bytes = generate(prompt)
                if not image_bytes:
                    raise ValueError("empty image returned")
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
