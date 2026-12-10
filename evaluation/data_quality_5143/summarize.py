"""Collect the final numbers into results/summary.json and results/failure_examples.json.

Usage: python summarize.py      (after run_pipeline.py + evaluate.py for dev and test, tag final)
"""
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DQ_DATA_DIR", "/data/hrm/eval-data/data_quality_5143"))
RES = HERE / "results"


def clip(t, n=500):
    t = t or ""
    return t if len(t) <= n else t[:n] + " …"


def main():
    labelled = {r["id"]: r for r in map(json.loads, open(DATA_DIR / "labelled.jsonl", encoding="utf-8"))}
    summary = {"tuning_on_dev": {}, "final": {}}
    for f in sorted(RES.glob("metrics_dev_v2_sim*.json")):
        m = json.loads(f.read_text(encoding="utf-8"))
        summary["tuning_on_dev"][f"quality_min_score={f.stem[-1]}"] = {
            k: m[k] for k in ("HQ_retention_rate", "LQ_conversion_rate", "LQ_components")}
    failures = []
    for split in ("dev", "test"):
        m = json.loads((RES / f"metrics_{split}_final.json").read_text(encoding="utf-8"))
        summary["final"][split] = {k: m[k] for k in (
            "n", "n_HQ", "n_LQ", "HQ_retention_rate", "LQ_conversion_rate", "pass", "LQ_components",
            "HQ_components", "confusion_matrix_label_x_outcome", "confusion_matrix_label_x_kept",
            "by_lang", "by_corruption", "removed_by_node", "pipeline_nodes", "judge_calls")}
        work = DATA_DIR / f"run_{split}_final"
        final = json.loads((work / "final.json").read_text(encoding="utf-8"))
        for p in json.loads((work / "per_sample_final.json").read_text(encoding="utf-8")):
            if p["success"]:
                continue
            r = labelled[p["id"]]
            failures.append({
                "split": split, "id": p["id"], "label": p["label"], "corruption": p["corruption"],
                "category": p["category"], "removed_by": p.get("removed_by"),
                "pipeline_quality_score": p.get("pipeline_quality_score"),
                "judge_score": p.get("judge_score"), "judge_raw": p.get("judge_raw"),
                "rule_problems": p.get("rule_problems"),
                "input_text": clip(r["text"]), "output_text": clip(final.get(p["id"], {}).get("text")),
            })
    (RES / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    (RES / "failure_examples.json").write_text(json.dumps(failures, ensure_ascii=False, indent=1), encoding="utf-8")
    # one illustrative row per (language, corruption type) for reviewers
    seen, samples = set(), []
    for r in labelled.values():
        key = (r["lang"], r["corruption"])
        if key not in seen:
            seen.add(key)
            samples.append({k: r.get(k) for k in ("id", "split", "lang", "label", "corruption",
                                                  "corruption_detail", "text")})
    samples.sort(key=lambda r: (r["lang"], r["corruption"]))
    (HERE / "sample_rows.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in samples), encoding="utf-8")
    for split, m in summary["final"].items():
        print(split, m["HQ_retention_rate"], m["LQ_conversion_rate"], m["LQ_components"])
    print("failures", len(failures))


if __name__ == "__main__":
    main()
