"""Round 2 data for metric (3) captioning (idempotent).

  * dev set: 100 images sampled (seed 51114) from the COCO Karpathy **val** split
    (`yerevann/coco-karpathy` validation parquet, 5000 images x 5 refs).  Used only to
    choose the captioning prompt / model.  Disjoint from the Karpathy test images.
  * style examples: 12 captions sampled (seed 51114) from the Karpathy **train** split
    (only captions of 8-12 words, i.e. around the COCO median length of 10 words, and not
    starting with "There", which the COCO annotation instructions forbid).
    They are pasted into the caption prompt as style examples (text only).

Outputs under $EVAL_DATA: coco_dev/items.jsonl, coco_dev/images/, coco_style_examples.json
"""
import json
import os
import random
from pathlib import Path

import pyarrow.parquet as pq

from prepare_data import HF, RAW, fetch, write_jsonl

SEED = 51114
DATA = Path(os.environ.get("EVAL_DATA", "/data/hrm/eval-data/modality_conversion_51114"))
FILES = {
    "coco_karpathy_validation.parquet": "datasets/yerevann/coco-karpathy/resolve/main/data/validation-00000-of-00001.parquet",
    "coco_karpathy_train.parquet": "datasets/yerevann/coco-karpathy/resolve/main/data/train-00000-of-00001.parquet",
}


def dev(n=100):
    out = DATA / "coco_dev"
    (out / "images").mkdir(parents=True, exist_ok=True)
    rows = pq.read_table(RAW / "coco_karpathy_validation.parquet").to_pylist()
    test_ids = {r["cocoid"] for r in pq.read_table(RAW / "coco_karpathy_test.parquet").to_pylist()}
    assert not test_ids & {r["cocoid"] for r in rows}
    rows = sorted(random.Random(SEED).sample(rows, n), key=lambda r: r["cocoid"])
    items = []
    for r in rows:
        path = out / "images" / r["filename"]
        fetch(r["url"], path)
        items.append({"id": f"coco_{r['cocoid']}", "cocoid": r["cocoid"], "image_path": str(path),
                      "references": [s.strip() for s in r["sentences"]]})
    write_jsonl(out / "items.jsonl", items)


def style_examples(n=12):
    rows = pq.read_table(RAW / "coco_karpathy_train.parquet", columns=["sentences", "cocoid"]).to_pylist()
    pool = [s.strip() for r in rows for s in r["sentences"]
            if 8 <= len(s.split()) <= 12 and not s.strip().lower().startswith("there ")]
    ex = random.Random(SEED).sample(pool, n)
    ex = [e[0].upper() + e[1:] + ("" if e.endswith(".") else ".") for e in ex]
    (DATA / "coco_style_examples.json").write_text(json.dumps(ex, indent=1) + "\n", encoding="utf-8")
    print("\n".join(ex))


if __name__ == "__main__":
    for name, rel in FILES.items():
        fetch(f"{HF}/{rel}", RAW / name)
    dev()
    style_examples()
