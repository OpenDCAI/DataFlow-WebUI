"""Verify the benchmark: every base pipeline must complete and pass its checker,
every broken case must FAIL when executed. Writes results/verify.json.

Usage (cwd = harness backend, MM_API_BASE/MM_API_KEY exported):
  python verify_cases.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from common import execute, install_pipeline  # noqa: E402
from harness_env import HarnessEnv  # noqa: E402
import cases as C  # noqa: E402

only = sys.argv[1].split(",") if len(sys.argv) > 1 else None
env = HarnessEnv("/data/hrm/eval-data/agent_self_repair_5143/verify_work")
report = {"bases": {}, "cases": {}}


def run(case):
    env.reset(case["id"])
    ds = env.register_dataset(case["id"], case["rows"])
    case = dict(case)
    case["config"] = json.loads(json.dumps(case["config"]).replace('"PLACEHOLDER"', json.dumps(env.chat_serving)))
    case["config"]["input_dataset"] = {"id": ds}
    pid = install_pipeline(env, case["id"], case["config"])
    task_id, status, err = execute(env, pid)
    ok, reason = False, "not completed"
    if status == "completed":
        _, rows, _ = env.final_rows(task_id)
        ok, reason = case["checker"](rows or [])
    return {"status": status, "checker_ok": ok, "checker_reason": reason, "error": err[:400]}


for name in C.BASES:
    if only and f"BASE_{name}" not in only:
        continue
    r = run(C.base_config(name, "x", "PLACEHOLDER"))
    report["bases"][name] = r
    print("[verify] BASE", name, r["status"], r["checker_ok"], r["checker_reason"], r["error"][:200], flush=True)

for case in C.CASES:
    if only and case[0] not in only:
        continue
    built = C.build_case(case, "x", "PLACEHOLDER")
    r = run(built)
    r["valid_broken_case"] = r["status"] != "completed"
    report["cases"][case[0]] = {"category": case[2], "error_injected": case[3], **r}
    print("[verify]", case[0], case[2], r["status"], "| broken_ok" if r["valid_broken_case"] else "| NOT FAILING",
          "|", r["error"][:300].replace("\n", " "), flush=True)

out = HERE / "results" / ("verify.json" if not only else "verify_partial.json")
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
print("[verify] DONE", flush=True)
