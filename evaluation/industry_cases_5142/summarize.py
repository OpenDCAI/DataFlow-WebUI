"""把 results/raw_*.jsonl 汇总成 results/summary.json，并打印 markdown 表。

统计口径：
  - 落地案例数 = 两次尝试内检查器通过的案例数；
  - 一次通过率 = 第 1 次尝试即通过的案例数 / 案例数；
  - 交付耗时 = agent 从拿到中文需求到交付「平台上已跑通且输出合格」的 pipeline 的墙钟时间
    （含 LLM 思考、全部工具调用、pipeline 实际执行；网关故障的等待时间不计入，单列 infra_wait_s）；
  - 复用案例：还要求 pipeline 里确实引用了前一案例注册的算子，且没有再注册功能重复的新算子。
"""
from __future__ import annotations

import glob
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import CASES  # noqa: E402

rows = defaultdict(list)
for f in sorted(glob.glob(str(HERE / "results" / "raw_*.jsonl"))):
    for line in open(f, encoding="utf-8"):
        r = json.loads(line)
        rows[(r["model"], r["case"])].append(r)

summary = {"note": "案例与样例数据均为本评测自行设计/手写合成，非真实客户落地数据。", "models": {}}
for model in sorted({m for m, _ in rows}):
    per_case, ops_table = [], []
    tok_p = tok_c = 0
    for c in CASES:
        atts = sorted(rows.get((model, c["id"]), []), key=lambda r: r["attempt"])
        if not atts:
            continue
        ok_att = next((a for a in atts if a["success"]), None)
        last = ok_att or atts[-1]
        minutes = sum((a.get("elapsed_s") or 0) for a in atts) / 60
        tok_p += sum(a.get("usage", {}).get("prompt_tokens", 0) for a in atts)
        tok_c += sum(a.get("usage", {}).get("completion_tokens", 0) for a in atts)
        per_case.append({
            "case": c["id"], "industry": c["industry"], "kind": c["kind"],
            "pass@1": atts[0]["success"], "pass@2": bool(ok_att), "attempts": len(atts),
            "minutes_total": round(minutes, 2),
            "minutes_delivered": round((ok_att or atts[-1]).get("elapsed_s", 0) / 60, 2),
            "turns": sum(a.get("turns", 0) for a in atts),
            "tool_calls": sum(a.get("tool_calls", 0) for a in atts),
            "tool_errors": sum(a.get("tool_errors", 0) for a in atts),
            "new_ops_used": last.get("new_ops_used"),
            "builtin_ops_reused": last.get("builtin_ops_reused"),
            "n_builtin_reused": last.get("n_builtin_reused"),
            "ops_in_pipeline": last.get("ops_in_pipeline"),
            "preregistered_op": last.get("preregistered_op"),
            "reuse_ok": last.get("reuse_ok"),
            "duplicate_ops": last.get("duplicate_ops"),
            "reason_last": last.get("reason"),
        })
        for ct in (last.get("contracts") or []):
            if ct.get("used_in_pipeline") and (ok_att is not None):
                ops_table.append({"case": c["id"], "industry": c["industry"], **ct})

    new_cases = [p for p in per_case if p["kind"] == "new"]
    reuse_cases = [p for p in per_case if p["kind"] == "reuse"]
    delivered = [p["minutes_delivered"] for p in per_case if p["pass@2"]]
    summary["models"][model] = {
        "cases": len(per_case),
        "landed": sum(p["pass@2"] for p in per_case),
        "landed_new_operator_cases": sum(p["pass@2"] for p in new_cases),
        "pass@1": sum(p["pass@1"] for p in per_case),
        "pass@1_rate": round(sum(p["pass@1"] for p in per_case) / max(1, len(per_case)), 3),
        "median_minutes_delivered": round(statistics.median(delivered), 2) if delivered else None,
        "max_minutes_delivered": round(max(delivered), 2) if delivered else None,
        "reuse_cases_ok": sum(bool(p["reuse_ok"]) and p["pass@2"] for p in reuse_cases),
        "reuse_cases": len(reuse_cases),
        "total_builtin_reuses": sum(p["n_builtin_reused"] or 0 for p in per_case if p["pass@2"]),
        "operators_generated": len(ops_table),
        "contract_ok": sum(bool(o.get("contract_ok")) for o in ops_table),
        "listed_after_registration": sum(bool(o.get("listed_after_registration")) for o in ops_table),
        "prompt_tokens": tok_p, "completion_tokens": tok_c,
        "per_case": per_case, "operators": ops_table,
    }

(HERE / "results" / "summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

for model, s in summary["models"].items():
    print(f"\n## {model}: 落地 {s['landed']}/{s['cases']}（其中需新写算子 {s['landed_new_operator_cases']}/10），"
          f"一次通过 {s['pass@1']}/{s['cases']} ({s['pass@1_rate']:.0%})，"
          f"交付耗时中位数 {s['median_minutes_delivered']} 分钟 / 最长 {s['max_minutes_delivered']} 分钟，"
          f"复用案例 {s['reuse_cases_ok']}/{s['reuse_cases']}，"
          f"tokens {s['prompt_tokens']}+{s['completion_tokens']}")
    print("\n| 案例 | 行业 | 类型 | 一次通过 | 两次内 | 交付(分钟) | 轮次 | 工具调用 | 新算子 | 复用的已有算子 |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for p in s["per_case"]:
        reuse_col = ", ".join(p["builtin_ops_reused"] or []) or "—"
        if p["kind"] == "reuse":
            reuse_col = f"**{p['preregistered_op']}**（前案例注册）" + (
                f" + {', '.join(p['builtin_ops_reused'])}" if p["builtin_ops_reused"] else "")
        print(f"| {p['case']} | {p['industry']} | {p['kind']} | {'✓' if p['pass@1'] else '✗'} | "
              f"{'✓' if p['pass@2'] else '✗'} | {p['minutes_delivered']} | {p['turns']} | {p['tool_calls']} | "
              f"{', '.join(p['new_ops_used'] or []) or '—'} | {reuse_col} |")
    print("\n| 算子 | 来源案例 | 类别(module_path) | init 签名 | run 签名 | get_desc zh/en | input_/output_ | 注册后可检索 |")
    print("|---|---|---|---|---|---|---|---|")
    for o in s["operators"]:
        print(f"| {o['name']} | {o['case']} | {o.get('module_path')} | `{o.get('init_signature')}` | "
              f"`{o.get('run_signature')}` | {'✓' if o.get('get_desc_zh') and o.get('get_desc_en') else '✗'} | "
              f"{'✓' if o.get('run_has_input_param') and o.get('run_has_output_param') else ('部分' if o.get('run_has_input_param') or o.get('run_has_output_param') else '✗')} | "
              f"{'✓' if o.get('listed_after_registration') else '✗'} |")
