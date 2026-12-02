"""Re-apply the (current) checkers to the executions already recorded for failed cases.

Why: during the run the gateway intermittently returned reasoning_content even with
reasoning_effort=none, so some LLM fields came back as "<think>..</think><answer>5</answer>".
The checkers were then made to read only the <answer> part (tasks.answer_text). This script
re-checks the *stored* outputs of every re-execution of a failed case — no new LLM calls,
no new agent attempts — and updates the raw record, marking it ``rechecked``.
Time-to-fix for a re-checked case = completed_at(fixing execution) - completed_at(initial failed execution).

Usage: python recheck.py results/raw_gpt-5.4-mini.jsonl [more files]
"""
from __future__ import annotations

import glob
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "agent_dev_cycle_5141"))
import cases as C  # noqa: E402

WORK = Path("/data/hrm/eval-data/agent_self_repair_5143/work")
BY_ID = {c[0]: c for c in C.CASES}


def ts(s):
    return datetime.fromisoformat(s).timestamp()


def sink_rows(rec, cfg_edges):
    details = list((rec.get("output") or {}).get("operators_detail", {}).values())
    sources = {e.get("source") for e in cfg_edges or []}
    sinks = [d for d in details if d.get("node_id") not in sources] or details
    sink = sorted(sinks, key=lambda d: d.get("index", 0))[-1]
    f = sink.get("output_file")
    if not f or not Path(f).exists():
        return []
    return [json.loads(l) for l in open(f, encoding="utf-8") if l.strip()]


for path in sys.argv[1:]:
    lines = [json.loads(l) for l in open(path, encoding="utf-8")]
    changed = 0
    for r in lines:
        if r.get("success") is not False:
            continue
        runs = sorted(glob.glob(str(WORK / f"{r['model']}_*" / "runs" / r["case"] / "tasks.json")), key=lambda p: Path(p).stat().st_mtime)
        if not runs:
            continue
        tasks = json.load(open(runs[-1]))["tasks"]
        execs = sorted(tasks.values(), key=lambda v: v.get("started_at") or "")
        checker = C.build_case(BY_ID[r["case"]], "x", "x")["checker"]
        t0 = ts(execs[0]["completed_at"])
        for i, ex in enumerate(execs[1:], 1):
            if ex.get("status") != "completed":
                continue
            cfg = ex.get("pipeline_config") or {}
            cfg = cfg.get("config", cfg)
            ok, reason = checker(sink_rows(ex, cfg.get("edges")))
            if ok:
                r.update(success=True, reason="ok (rechecked: reasoning wrapper stripped)", rechecked=True,
                         fixed_at_round=i, time_to_fix_s=round(ts(ex["completed_at"]) - t0, 1))
                changed += 1
                break
    with open(path, "w", encoding="utf-8") as f:
        for r in lines:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(path, "rechecked ->", changed, "case(s) now pass")
