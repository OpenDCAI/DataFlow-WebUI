"""Aggregate raw_*.jsonl into results/summary.json and print a markdown table.

Time accounting (conservative):
  - a task's agent time = sum of the wall-clock of all its attempts (attempt 2 runs only
    if attempt 1 failed);
  - if both attempts fail, the engineer still has to do it by hand, so the effective
    time = agent time spent + the full human baseline.
  reduction = 1 - sum(effective time) / sum(human baseline)
"""
from __future__ import annotations

import glob
import json
import statistics
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(HERE))
from tasks import BASELINE_MIN, TASKS  # noqa: E402

CAT_ZH = {"rule": "规则清洗/过滤", "llm": "单步 LLM 处理", "combo": "多算子组合", "newop": "需新写并注册算子"}
rows = defaultdict(list)
for f in sorted(glob.glob(str(HERE / "results" / "raw_*.jsonl"))):
    for line in open(f, encoding="utf-8"):
        r = json.loads(line)
        rows[(r["model"], r["task"])].append(r)

summary = {"baseline_minutes": BASELINE_MIN, "models": {}}
for model in sorted({m for m, _ in rows}):
    per_task, by_cat = [], defaultdict(lambda: {"n": 0, "pass1": 0, "pass2": 0, "agent_min": 0.0, "eff_min": 0.0, "base_min": 0.0})
    tok_p = tok_c = 0
    for t in TASKS:
        atts = sorted(rows.get((model, t["id"]), []), key=lambda r: r["attempt"])
        if not atts:
            continue
        agent_min = sum((a.get("elapsed_s") or 0) for a in atts) / 60
        ok = any(a["success"] for a in atts)
        base = BASELINE_MIN[t["category"]]
        eff = agent_min if ok else agent_min + base
        tok_p += sum(a.get("usage", {}).get("prompt_tokens", 0) for a in atts)
        tok_c += sum(a.get("usage", {}).get("completion_tokens", 0) for a in atts)
        per_task.append({
            "task": t["id"], "category": t["category"], "pass@1": atts[0]["success"], "pass@2": ok,
            "attempts": len(atts), "agent_minutes": round(agent_min, 2), "baseline_minutes": base,
            "effective_minutes": round(eff, 2), "turns": sum(a.get("turns", 0) for a in atts),
            "tool_calls": sum(a.get("tool_calls", 0) for a in atts), "ops": atts[-1].get("ops"),
            "reason_last": atts[-1].get("reason")})
        c = by_cat[t["category"]]
        c["n"] += 1
        c["pass1"] += atts[0]["success"]
        c["pass2"] += ok
        c["agent_min"] += agent_min
        c["eff_min"] += eff
        c["base_min"] += base
    tot_base = sum(c["base_min"] for c in by_cat.values())
    tot_eff = sum(c["eff_min"] for c in by_cat.values())
    succ_times = [p["agent_minutes"] for p in per_task if p["pass@2"]]
    cats = {k: {**v, "agent_min": round(v["agent_min"], 1), "eff_min": round(v["eff_min"], 1),
                "reduction": round(1 - v["eff_min"] / v["base_min"], 3)} for k, v in by_cat.items()}
    summary["models"][model] = {
        "tasks": len(per_task), "pass@1": sum(p["pass@1"] for p in per_task),
        "pass@2": sum(p["pass@2"] for p in per_task),
        "baseline_total_min": tot_base, "effective_total_min": round(tot_eff, 1),
        "time_reduction": round(1 - tot_eff / tot_base, 3) if tot_base else None,
        "median_agent_min_successful": round(statistics.median(succ_times), 2) if succ_times else None,
        "max_agent_min_successful": round(max(succ_times), 2) if succ_times else None,
        "prompt_tokens": tok_p, "completion_tokens": tok_c,
        "by_category": cats, "per_task": per_task}

(HERE / "results" / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
for model, s in summary["models"].items():
    print(f"\n## {model}: pass@1 {s['pass@1']}/{s['tasks']}, pass@2 {s['pass@2']}/{s['tasks']}, "
          f"time reduction {s['time_reduction']:.1%}, median agent time {s['median_agent_min_successful']} min, "
          f"tokens {s['prompt_tokens']}+{s['completion_tokens']}")
    print("| 类别 | 任务数 | pass@1 | pass@2 | 人工基线(分钟) | agent 有效耗时(分钟) | 缩短 |")
    print("|---|---|---|---|---|---|---|")
    for k in ("rule", "llm", "combo", "newop"):
        if k in s["by_category"]:
            c = s["by_category"][k]
            print(f"| {CAT_ZH[k]} | {c['n']} | {c['pass1']} | {c['pass2']} | {c['base_min']} | {c['eff_min']} | {c['reduction']:.1%} |")
    print("\n| 任务 | 类别 | pass@1 | pass@2 | agent 分钟 | 轮次 | 工具调用 | 使用算子 | 备注 |")
    print("|---|---|---|---|---|---|---|---|---|")
    for p in s["per_task"]:
        print(f"| {p['task']} | {p['category']} | {'✓' if p['pass@1'] else '✗'} | {'✓' if p['pass@2'] else '✗'} | "
              f"{p['agent_minutes']} | {p['turns']} | {p['tool_calls']} | {', '.join(p['ops'] or [])} | "
              f"{'' if p['pass@2'] else p['reason_last'][:60]} |")
