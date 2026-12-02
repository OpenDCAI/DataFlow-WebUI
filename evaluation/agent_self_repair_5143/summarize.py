"""Aggregate results/raw_*.jsonl into results/summary.json + markdown tables.

Manual-debugging-time reduction (documented estimate, see README):
  human minutes per error category (HUMAN_DEBUG_MIN) vs. measured agent time.
  For a case the agent did NOT fix, the human still debugs it after the agent gave up:
  effective = agent time + human estimate.
"""
from __future__ import annotations

import glob
import json
import statistics
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent

HUMAN_DEBUG_MIN = {
    "field_name": 10, "serving": 10, "init_run_misplaced": 15, "param_type": 15, "missing_param": 10,
    "unknown_operator": 15, "prompt_template": 20, "code_string": 15, "dag_edge": 25, "bad_data": 30,
}
CAT_ZH = {
    "field_name": "字段名错误", "serving": "serving 缺失/无效", "init_run_misplaced": "init/run 参数放错",
    "param_type": "参数类型错误", "missing_param": "缺少必填参数", "unknown_operator": "算子名不存在",
    "prompt_template": "prompt_template 错误", "code_string": "process_fn/lambda 代码错误",
    "dag_edge": "DAG 连线错误", "bad_data": "脏数据导致运行时异常",
}

summary = {"human_debug_minutes": HUMAN_DEBUG_MIN, "models": {}}
by_model = defaultdict(dict)
for f in sorted(glob.glob(str(HERE / "results" / "raw_*.jsonl"))):
    for line in open(f, encoding="utf-8"):
        r = json.loads(line)
        if r.get("success") is not None:
            by_model[r["model"]][r["case"]] = r  # one record per case (later file wins)
for model, case_map in by_model.items():
    recs = sorted(case_map.values(), key=lambda r: r["case"])
    cats = defaultdict(lambda: {"n": 0, "fixed": 0, "agent_min": 0.0, "eff_min": 0.0, "human_min": 0, "rounds": []})
    for r in recs:
        c = cats[r["category"]]
        h = HUMAN_DEBUG_MIN[r["category"]]
        t = (r["time_to_fix_s"] if r["success"] else (r.get("elapsed_s") or 0)) / 60
        c["n"] += 1
        c["fixed"] += bool(r["success"])
        c["agent_min"] += t
        c["eff_min"] += t if r["success"] else t + h
        c["human_min"] += h
        if r["success"]:
            c["rounds"].append(r["fixed_at_round"])
    fixed = [r for r in recs if r["success"]]
    tot_h = sum(c["human_min"] for c in cats.values())
    tot_e = sum(c["eff_min"] for c in cats.values())
    summary["models"][model] = {
        "cases": len(recs), "fixed": len(fixed), "auto_fix_rate": round(len(fixed) / len(recs), 3),
        "median_rounds_to_fix": statistics.median([r["fixed_at_round"] for r in fixed]) if fixed else None,
        "median_seconds_to_fix": statistics.median([r["time_to_fix_s"] for r in fixed]) if fixed else None,
        "fixed_in_round_1": sum(r["fixed_at_round"] == 1 for r in fixed),
        "human_total_min": tot_h, "effective_total_min": round(tot_e, 1),
        "debug_time_reduction": round(1 - tot_e / tot_h, 3),
        "used_error_detail_rate": round(sum(r.get("used_error_detail", False) for r in recs) / len(recs), 3),
        "prompt_tokens": sum((r.get("usage") or {}).get("prompt_tokens", 0) for r in recs),
        "completion_tokens": sum((r.get("usage") or {}).get("completion_tokens", 0) for r in recs),
        "by_category": {k: {**v, "agent_min": round(v["agent_min"], 1), "eff_min": round(v["eff_min"], 1),
                            "reduction": round(1 - v["eff_min"] / v["human_min"], 3)} for k, v in cats.items()},
        "per_case": [{k: r.get(k) for k in ("case", "base", "category", "error_injected", "success", "fixed_at_round",
                                            "rounds_used", "time_to_fix_s", "elapsed_s", "turns", "tool_calls",
                                            "used_error_detail", "used_validate", "reason", "agent_summary")}
                     for r in recs],
    }

(HERE / "results" / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
for model, s in summary["models"].items():
    print(f"\n## {model}: auto-fix {s['fixed']}/{s['cases']} = {s['auto_fix_rate']:.1%}, median rounds "
          f"{s['median_rounds_to_fix']}, median {s['median_seconds_to_fix']} s, debug-time reduction "
          f"{s['debug_time_reduction']:.1%}, tokens {s['prompt_tokens']}+{s['completion_tokens']}")
    print("| 错误类别 | 用例数 | 自动修复 | 修复率 | 人工排障估计(分钟) | agent 有效耗时(分钟) | 缩短 |")
    print("|---|---|---|---|---|---|---|")
    for k in HUMAN_DEBUG_MIN:
        if k in s["by_category"]:
            c = s["by_category"][k]
            print(f"| {CAT_ZH[k]} | {c['n']} | {c['fixed']} | {c['fixed'] / c['n']:.0%} | {c['human_min']} | "
                  f"{c['eff_min']} | {c['reduction']:.0%} |")
    print("\n| 用例 | 注入的错误 | 修复 | 第几轮修好 | 用时(秒) |")
    print("|---|---|---|---|---|")
    for r in s["per_case"]:
        print(f"| {r['case']} | {r['error_injected']} | {'✓' if r['success'] else '✗'} | "
              f"{r['fixed_at_round'] or '-'} | {r['time_to_fix_s'] or '-'} |")
