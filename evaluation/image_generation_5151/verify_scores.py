#!/usr/bin/env python3
"""Recompute the published image scores from the files kept in this directory.

Two checks, standard library only, no network access:

1. overall = (perception + chinese_ocr) / 2 for every row of results/image_report.csv
2. perception = mean(five level-1 dimensions) / 100, recomputed from the
   Qwen-Image-Bench score files in results/; chinese_ocr likewise from the
   LongText-Bench score files.

Per-sample artifacts (judged.jsonl, ocr.jsonl, generated images) stay on the
Hugging Face dataset MewtwoX23/AIGC_PKU; this script never downloads them.
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
CSV_PATH = RESULTS / "image_report.csv"
TOLERANCE = 1e-4  # the CSV is published rounded to four decimals

QWEN_FILES = {
    "gpt-image-2 + GEMS": "qwen_image_bench_gems_scores.json",
    "gpt-image-2 + SCOPE": "qwen_image_bench_scope_scores.json",
}
LONGTEXT_FILES = {
    "gpt-image-2": "longtext_bench_gpt_image_2_scores.json",
    "gpt-image-2 + GEMS": "longtext_bench_gems_scores.json",
    "gpt-image-2 + SCOPE": "longtext_bench_scope_scores.json",
}


def load_rows(path):
    with path.open(encoding="utf-8") as handle:
        return [
            {
                "method": row["method"],
                "perception": float(row["perception"]),
                "ocr": float(row["ocr"]),
                "overall": float(row["overall"]),
            }
            for row in csv.DictReader(handle)
        ]


def read_json(name):
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else CSV_PATH
    rows = load_rows(path)
    if not rows:
        print(path, "no rows")
        return 1

    problems = []
    print("%-26s%11s%9s%9s%12s" % ("method", "perception", "ocr", "overall", "recomputed"))
    for row in rows:
        recomputed = (row["perception"] + row["ocr"]) / 2
        flag = "" if abs(recomputed - row["overall"]) <= TOLERANCE else "  <-- mismatch"
        print(
            "%-26s%11.4f%9.4f%9.4f%12.4f%s"
            % (row["method"], row["perception"], row["ocr"], row["overall"], recomputed, flag)
        )
        if flag:
            problems.append("%s: overall" % row["method"])

    print()
    for row in rows:
        method = row["method"]
        if method in QWEN_FILES:
            scores = read_json(QWEN_FILES[method])
            perception = sum(scores["level1"].values()) / len(scores["level1"]) / 100
            ok = abs(perception - row["perception"]) <= TOLERANCE
            print("perception  %-24s file=%.4f  csv=%.4f  %s"
                  % (method, perception, row["perception"], "ok" if ok else "MISMATCH"))
            if not ok:
                problems.append("%s: perception" % method)
        if method in LONGTEXT_FILES:
            scores = read_json(LONGTEXT_FILES[method])
            ok = abs(scores["ocr"] - row["ocr"]) <= TOLERANCE
            print("chinese ocr %-24s file=%.4f  csv=%.4f  n=%d  %s"
                  % (method, scores["ocr"], row["ocr"], scores["n"], "ok" if ok else "MISMATCH"))
            if not ok:
                problems.append("%s: ocr" % method)

    best = max(rows, key=lambda r: r["overall"])
    print("\nrows=%d  best=%s  overall=%.4f" % (len(rows), best["method"], best["overall"]))
    if problems:
        print("failed: " + ", ".join(problems))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
