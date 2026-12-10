"""Download and sample the evaluation data (idempotent).

Data goes to $EVAL_DATA (default /data/hrm/eval-data/modality_conversion_51114):
  * AISHELL-1 test (Mandarin ASR): shard 0/3 of the HF parquet copy
    `AudioLLMs/aishell_1_zh_test` (2307 utts, ~360MB); 400 utterances sampled.
  * LibriSpeech test-clean (English ASR): shard 0 of `openslr/librispeech_asr`
    (all/test.clean); 200 utterances sampled.
  * COCO Karpathy test split captions (`yerevann/coco-karpathy`, 5000 images x 5
    refs); 100 images sampled and fetched from images.cocodataset.org.
  * PartiPrompts (`nateraw/parti-prompts`, 1632 prompts); 6 per category for the
    11 non-"Abstract" categories = 66 prompts.
All sampling uses random seed 51114.  Needs HF_ENDPOINT reachable (hf-mirror).
"""
import csv
import io
import json
import os
import random
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq
import soundfile as sf

SEED = 51114
DATA = Path(os.environ.get("EVAL_DATA", "/data/hrm/eval-data/modality_conversion_51114"))
HF = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com").rstrip("/")
RAW = DATA / "raw"
FILES = {
    "aishell_test0.parquet": "datasets/AudioLLMs/aishell_1_zh_test/resolve/main/data/test-00000-of-00003.parquet",
    "librispeech_test_clean.parquet": "datasets/openslr/librispeech_asr/resolve/main/all/test.clean/0000.parquet",
    "coco_karpathy_test.parquet": "datasets/yerevann/coco-karpathy/resolve/main/data/test-00000-of-00001.parquet",
    "PartiPrompts.tsv": "datasets/nateraw/parti-prompts/resolve/main/PartiPrompts.tsv",
}


def fetch(url, path):
    if path.exists() and path.stat().st_size > 0:
        return
    tmp = path.with_suffix(path.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "eval-client"})
    with urllib.request.urlopen(req, timeout=600) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    tmp.rename(path)


def write_jsonl(path, rows):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"{path}: {len(rows)} rows")


def aishell(n=400):
    out = DATA / "aishell"
    (out / "wav").mkdir(parents=True, exist_ok=True)
    table = pq.read_table(RAW / "aishell_test0.parquet")
    idx = sorted(random.Random(SEED).sample(range(table.num_rows), n))
    rows = []
    for i in idx:
        rec = table.slice(i, 1).to_pylist()[0]
        wav = out / "wav" / f"aishell1_test0_{i:05d}.wav"
        if not wav.exists():
            wav.write_bytes(rec["context"]["bytes"])
        rows.append({"dataset": "aishell1", "recording_id": f"test0_{i:05d}", "audio_path": str(wav),
                     "language": "zh", "split": "test", "text": rec["answer"].strip(),
                     "recognition_scope": {"mode": "full_audio"}, "segmentation": "preserve"})
    write_jsonl(out / "records.jsonl", rows)


def librispeech(n=200):
    out = DATA / "librispeech"
    (out / "wav").mkdir(parents=True, exist_ok=True)
    table = pq.read_table(RAW / "librispeech_test_clean.parquet", columns=["audio", "text", "id"])
    idx = sorted(random.Random(SEED).sample(range(table.num_rows), n))
    rows = []
    for i in idx:
        rec = table.slice(i, 1).to_pylist()[0]
        wav = out / "wav" / f"{rec['id']}.wav"
        if not wav.exists():  # source is FLAC bytes; store as 16-bit WAV
            data, sr = sf.read(io.BytesIO(rec["audio"]["bytes"]))
            sf.write(wav, data, sr, subtype="PCM_16")
        rows.append({"dataset": "librispeech", "recording_id": rec["id"], "audio_path": str(wav),
                     "language": "en", "split": "test", "text": rec["text"].strip(),
                     "recognition_scope": {"mode": "full_audio"}, "segmentation": "preserve"})
    write_jsonl(out / "records.jsonl", rows)


def coco(n=100):
    out = DATA / "coco"
    (out / "images").mkdir(parents=True, exist_ok=True)
    rows = pq.read_table(RAW / "coco_karpathy_test.parquet").to_pylist()
    rows = sorted(random.Random(SEED).sample(rows, n), key=lambda r: r["cocoid"])
    items = []
    for r in rows:
        path = out / "images" / r["filename"]
        fetch(r["url"], path)
        items.append({"id": f"coco_{r['cocoid']}", "cocoid": r["cocoid"], "image_path": str(path),
                      "references": [s.strip() for s in r["sentences"]]})
    write_jsonl(out / "items.jsonl", items)


def parti(per_category=6):
    with open(RAW / "PartiPrompts.tsv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    rng = random.Random(SEED)
    cats = sorted({r["Category"] for r in rows} - {"Abstract"})
    items = []
    for cat in cats:
        pool = [r for r in rows if r["Category"] == cat]
        for r in rng.sample(pool, per_category):
            items.append({"id": f"parti_{len(items):03d}", "prompt": r["Prompt"].strip(),
                          "category": cat, "challenge": r["Challenge"]})
    (DATA / "parti").mkdir(parents=True, exist_ok=True)
    write_jsonl(DATA / "parti" / "prompts.jsonl", items)


if __name__ == "__main__":
    RAW.mkdir(parents=True, exist_ok=True)
    for name, rel in FILES.items():
        fetch(f"{HF}/{rel}", RAW / name)
    aishell()
    librispeech()
    coco()
    parti()
