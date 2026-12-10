"""Score baseline vs fusion (and the optional direct-VLM reference) and write results/*.json.

Usage: python analyze.py <work_dir> [direct_vlm.jsonl]
"""
import json
import math
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = Path(sys.argv[1]).resolve()
DIRECT = Path(sys.argv[2]) if len(sys.argv) > 2 else None
RES = HERE / "results"
RES.mkdir(exist_ok=True)
ANS = re.compile(r"Answer\s*[:：]\s*\**\s*\(?([A-E])\b")


def pick(text):
    found = ANS.findall(str(text or ""))
    return found[-1] if found else None


summary = json.loads((WORK / "run_summary.json").read_text())
nodes = {n["node_id"]: n for n in summary["nodes"]}
rows = [json.loads(l) for l in open(nodes["fuse"]["output_file"], encoding="utf-8")]
direct = {}
if DIRECT and DIRECT.exists():
    direct = {d["id"]: d.get("direct_vlm_response") for d in map(json.loads, open(DIRECT, encoding="utf-8"))}

for r in rows:
    r["baseline_pred"] = pick(r.get("baseline_response"))
    r["fusion_pred"] = pick(r.get("fusion_response"))
    r["b_ok"] = r["baseline_pred"] == r["gold"]
    r["f_ok"] = r["fusion_pred"] == r["gold"]
    if direct:
        r["direct_vlm_response"] = direct.get(r["id"])
        r["d_ok"] = pick(r["direct_vlm_response"]) == r["gold"]
n = len(rows)


def acc(key, subset=None):
    s = subset if subset is not None else rows
    return sum(r[key] for r in s) / len(s) if s else float("nan")


# paired bootstrap CI of the absolute gain (fusion - baseline), in accuracy points
random.seed(0)
diffs = [r["f_ok"] - r["b_ok"] for r in rows]
boots = sorted(sum(random.choice(diffs) for _ in range(n)) / n for _ in range(10000))
ci = (boots[249], boots[9749])

# exact two-sided McNemar test
b01 = sum(1 for r in rows if not r["b_ok"] and r["f_ok"])  # fixed by fusion
b10 = sum(1 for r in rows if r["b_ok"] and not r["f_ok"])  # broken by fusion
k, m = min(b01, b10), b01 + b10
p = min(1.0, 2 * sum(math.comb(m, i) for i in range(k + 1)) / 2 ** m) if m else 1.0

base_acc, fus_acc = acc("b_ok"), acc("f_ok")
per = defaultdict(list)
for r in rows:
    per[r["subject"]].append(r)
by_subject = {s: {"n": len(v), "baseline_acc": round(acc("b_ok", v), 4), "fusion_acc": round(acc("f_ok", v), 4),
                  **({"direct_vlm_acc": round(acc("d_ok", v), 4)} if direct else {})}
              for s, v in sorted(per.items())}
cats = defaultdict(list)
for r in rows:
    cats[r["category"]].append(r)
top_categories = {c: {"n": len(v), "baseline_acc": round(acc("b_ok", v), 4), "fusion_acc": round(acc("f_ok", v), 4)}
                  for c, v in sorted(cats.items(), key=lambda kv: -len(kv[1]))[:12]}

len_words = lambda key: sum(len(str(r.get(key) or "").split()) for r in rows) / n
result = {
    "metric": "5.1.1.1.4-5 长链融合：多模态推理任务中性能提升 >= 5%（相对单模态基线）",
    "benchmark": "ScienceQA test split, IMG subset (questions with an image), random sample",
    "n": n,
    "answer_model": summary["answer_model"],
    "vlm_model": summary["vlm_model"],
    "baseline_text_only_acc": round(base_acc, 4),
    "fusion_long_chain_acc": round(fus_acc, 4),
    "absolute_gain_points": round(100 * (fus_acc - base_acc), 2),
    "relative_gain_pct": round(100 * (fus_acc - base_acc) / base_acc, 2),
    "abs_gain_95ci_points_paired_bootstrap": [round(100 * ci[0], 2), round(100 * ci[1], 2)],
    "mcnemar": {"fixed_by_fusion": b01, "broken_by_fusion": b10, "p_value_exact": p},
    "unparsed": {"baseline": sum(r["baseline_pred"] is None for r in rows),
                 "fusion": sum(r["fusion_pred"] is None for r in rows)},
    "avg_words": {"image_desc": round(len_words("image_desc"), 1),
                  "baseline_chain": round(len_words("baseline_response"), 1),
                  "fusion_chain": round(len_words("fusion_response"), 1)},
    "threshold_points": 5.0,
    "met_absolute": (fus_acc - base_acc) * 100 >= 5.0,
    "met_relative": (fus_acc - base_acc) / base_acc * 100 >= 5.0,
    "by_subject": by_subject,
    "top_categories": top_categories,
    "harness_run": summary,
}
if direct:
    result["reference_direct_vlm_with_image_acc"] = round(acc("d_ok"), 4)
    result["reference_direct_vlm_missing"] = sum(direct.get(r["id"]) is None for r in rows)
(RES / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))

# small demo of the produced long-chain records: verified chains (fusion answer == gold),
# preferring ones the text-only baseline got wrong.
verified = [r for r in rows if r["f_ok"]]
verified.sort(key=lambda r: (r["b_ok"], r["id"]))
with open(RES / "long_chain_samples.jsonl", "w", encoding="utf-8") as f:
    for r in verified[:40]:
        f.write(json.dumps({k: r.get(k) for k in (
            "id", "subject", "category", "question", "hint", "options", "gold", "image_desc",
            "fusion_response", "fusion_pred", "baseline_response", "baseline_pred")}
            | {"image_ref": f"ScienceQA test (HF derek-thomas/ScienceQA) row {int(r['id'][-4:])}"},
            ensure_ascii=False) + "\n")
print(json.dumps({k: v for k, v in result.items() if k not in ("harness_run", "top_categories")},
                 ensure_ascii=False, indent=2))
