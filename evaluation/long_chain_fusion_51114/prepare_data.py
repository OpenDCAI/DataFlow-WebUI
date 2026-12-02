"""Download (if needed) and sample the ScienceQA test IMG subset for metric 5.1.1.1.4-5.

Usage: python prepare_data.py [n=400] [seed=2026]
Writes <DATA>/images/*.png and <DATA>/scienceqa_img_sample.jsonl
"""
import io
import json
import os
import sys
import urllib.request
from pathlib import Path

import pandas as pd
from PIL import Image

DATA = Path(os.environ.get("LCF_DATA", "/data/hrm/eval-data/long_chain_fusion_51114"))
URL = ("https://hf-mirror.com/datasets/derek-thomas/ScienceQA/resolve/main/data/"
       "test-00000-of-00001-f0e719df791966ff.parquet")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 400
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 2026
LETTERS = "ABCDE"

DATA.mkdir(parents=True, exist_ok=True)
parquet = DATA / "scienceqa_test.parquet"
if not parquet.exists():
    print("downloading", URL)
    urllib.request.urlretrieve(URL, parquet)

df = pd.read_parquet(parquet)
df["qid"] = df.index  # row index in the official HF test split
img = df[df["image"].notna()]
print(f"test split: {len(df)} questions, IMG subset: {len(img)}")
sample = img.sample(n=min(N, len(img)), random_state=SEED).sort_values("qid")

(DATA / "images").mkdir(exist_ok=True)
rows = []
for _, r in sample.iterrows():
    path = DATA / "images" / f"sqa_test_{r.qid:04d}.png"
    if not path.exists():
        Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB").save(path)
    choices = list(r["choices"])
    rows.append({
        "id": f"sqa_test_{r.qid:04d}",
        "image_path": str(path),
        "question": r["question"],
        "hint": r["hint"] or "(none)",
        "options": "\n".join(f"{LETTERS[i]}. {c}" for i, c in enumerate(choices)),
        "n_choices": len(choices),
        "gold": LETTERS[int(r["answer"])],
        "subject": r["subject"],
        "category": r["category"],
        "grade": r["grade"],
    })
out = DATA / "scienceqa_img_sample.jsonl"
out.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
print(f"wrote {len(rows)} rows -> {out}")
print(pd.Series([x["subject"] for x in rows]).value_counts().to_string())
