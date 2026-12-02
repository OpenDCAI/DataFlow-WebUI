"""5.1.4.3 self-repair evaluation driver.

For each broken case: fresh registries -> register data + chat serving -> install the
broken pipeline -> execute it once via the MCP tool (fails) -> hand the failure to the
scripted agent. The agent may call get_execution_error_detail / validate_pipeline_config /
get_operator_detail_by_name / update_pipeline / execute_pipeline ...; at most
MAX_ROUNDS re-executions (repair rounds), no human input.
Success = some re-execution completes AND its output passes the original checker.

Usage (cwd = harness backend):
  python run_self_repair.py --model gpt-5.4-mini --out results/raw_gpt-5.4-mini.jsonl [--cases E01,E02]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

ap = argparse.ArgumentParser()
ap.add_argument("--model", default="gpt-5.4-mini")
ap.add_argument("--cases", default="")
ap.add_argument("--max-rounds", type=int, default=3)
ap.add_argument("--max-turns", type=int, default=30)
ap.add_argument("--work", default="/data/hrm/eval-data/agent_self_repair_5143/work")
ap.add_argument("--out", required=True)
args = ap.parse_args()

from common import execute, install_pipeline  # noqa: E402
from harness_env import HarnessEnv  # noqa: E402
from agent import Agent, GatewayError, system_prompt  # noqa: E402
import cases as C  # noqa: E402

env = HarnessEnv(Path(args.work) / f"{args.model}_{os.getpid()}")
SYSTEM = system_prompt(include_builder=True)
done = set()
if os.path.exists(args.out):
    done = {json.loads(l)["case"] for l in open(args.out, encoding="utf-8")}


class BudgetedEnv:
    """Proxy that caps execute_pipeline re-runs at MAX_ROUNDS and records them."""

    def __init__(self, inner, max_rounds):
        self.inner, self.max_rounds, self.executions = inner, max_rounds, []

    def openai_tools(self):
        return self.inner.openai_tools()

    def call_tool(self, name, arguments):
        if name in ("execute_pipeline", "execute_pipeline_async"):
            if len(self.executions) >= self.max_rounds:
                return (f"ERROR: repair budget exhausted ({self.max_rounds} re-executions already used). "
                        "Call finish now.")
            if name == "execute_pipeline_async":
                return "ERROR: async execution is disabled in this evaluation; use execute_pipeline."
            t = time.time()
            res = self.inner.call_tool(name, arguments)
            status = "error"
            task_id = None
            try:
                d = json.loads(res)["data"]
                status, task_id = d.get("status"), d.get("task_id")
            except Exception:  # noqa: BLE001
                pass
            self.executions.append({"task_id": task_id, "status": status, "t": time.time(),
                                    "infra_wait": getattr(getattr(self, "agent", None), "infra_wait", 0.0)})
            return res
        return self.inner.call_tool(name, arguments)


def run_case(raw):
    built = C.build_case(raw, "x", "PLACEHOLDER")
    env.reset(built["id"])
    ds = env.register_dataset(built["id"], built["rows"])
    cfg = json.loads(json.dumps(built["config"]).replace('"PLACEHOLDER"', json.dumps(env.chat_serving)))
    cfg["input_dataset"] = {"id": ds}
    pid = install_pipeline(env, f"{built['base']}_pipeline", cfg)
    task0, status0, err0 = execute(env, pid)
    rec = {"case": built["id"], "base": built["base"], "category": built["category"], "error_injected": built["error"],
           "model": args.model, "initial_status": status0, "initial_error": err0[:300]}
    if status0 == "completed":
        rec.update(success=None, reason="case did not fail initially; excluded")
        return rec
    benv = BudgetedEnv(env, args.max_rounds)
    user = (f"平台上的 pipeline（id = {pid}）刚刚执行失败了，task_id = {task0}。\n"
            f"这个 pipeline 的用途：{built['desc']}\n"
            "请按 skill 中的“执行失败修复循环”自行诊断并修复：用 get_execution_error_detail 查看失败原因，"
            "必要时 validate_pipeline_config / get_operator_detail_by_name，"
            f"用 update_pipeline 修改这个 pipeline 后用 execute_pipeline 重新执行。最多允许重新执行 {args.max_rounds} 次。"
            "不要改变 pipeline 的用途，也不要删除必要的处理步骤。修好后调用 finish(task_id=成功执行的 task_id)。")
    agent = Agent(benv, args.model, max_turns=args.max_turns,
                  log_path=str(env.run_dir / "trajectory.jsonl"))
    benv.agent = agent
    t0 = time.time()
    try:
        res = agent.run(SYSTEM, user)
    except GatewayError as e:
        return {"case": built["id"], "infra_error": str(e)}
    # success: the last completed re-execution passes the checker
    ok, reason, fixed_round, fix_time = False, "no re-execution completed", None, None
    for i, ex in enumerate(benv.executions, 1):
        if ex["status"] == "completed" and ex["task_id"]:
            _, rows, _ = env.final_rows(ex["task_id"])
            ok, reason = built["checker"](rows or [])
            if ok:
                fixed_round, fix_time = i, round(ex["t"] - t0 - ex["infra_wait"], 1)
                break
        else:
            reason = f"round {i}: execution {ex['status']}"
    rec.update({
        "success": ok, "reason": reason, "rounds_used": len(benv.executions), "fixed_at_round": fixed_round,
        "time_to_fix_s": fix_time, "used_error_detail": "get_execution_error_detail" in res.get("tool_call_names", []),
        "used_validate": "validate_pipeline_config" in res.get("tool_call_names", []),
        **{k: v for k, v in res.items() if k not in ("finished",)},
        "agent_summary": ((res.get("finished") or {}).get("summary") or "")[:400],
    })
    return rec


with open(args.out, "a", encoding="utf-8") as out:
    for raw in C.CASES:
        wanted = args.cases.split(",") if args.cases else C.SELECTED
        if raw[0] not in wanted or raw[0] in done:
            continue
        r = run_case(raw)
        if "infra_error" in r:  # not recorded; rerunning the command resumes
            print(f"[repair] {r['case']} INFRA ERROR {r['infra_error']}", flush=True)
            continue
        out.write(json.dumps(r, ensure_ascii=False) + "\n")
        out.flush()
        print(f"[repair] {r['case']} {r['category']} success={r['success']} rounds={r.get('rounds_used')} "
              f"t={r.get('time_to_fix_s')} :: {str(r.get('reason'))[:200]}", flush=True)
print("[repair] ALL DONE", flush=True)
