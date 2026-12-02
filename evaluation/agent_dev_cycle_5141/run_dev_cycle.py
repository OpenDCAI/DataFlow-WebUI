"""5.1.4.1 dev-cycle evaluation driver.

Usage (cwd = harness backend, MM_API_BASE/MM_API_KEY exported):
  python run_dev_cycle.py --model gpt-5.4-mini [--tasks R1,L1] [--attempts 2] --out results/raw_<model>.jsonl

For every task: fresh registries, register the task's input JSONL as a dataset and
a chat serving, give the NL requirement to the scripted agent, then check the
output of the execution the agent hands back via finish(task_id).
A second attempt (fresh state) is run only when the first one fails.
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
ap.add_argument("--tasks", default="")
ap.add_argument("--attempts", type=int, default=2)
ap.add_argument("--max-turns", type=int, default=40)
ap.add_argument("--work", default="/data/hrm/eval-data/agent_dev_cycle_5141/work")
ap.add_argument("--out", required=True)
args = ap.parse_args()

from harness_env import HarnessEnv  # noqa: E402
from agent import Agent, GatewayError, system_prompt  # noqa: E402
from tasks import TASKS  # noqa: E402

t_init = time.time()
env = HarnessEnv(Path(args.work) / f"{args.model}_{os.getpid()}")
print(f"[eval] env ready in {time.time() - t_init:.0f}s", flush=True)
SYSTEM = system_prompt(include_builder=True)
selected = [t for t in TASKS if not args.tasks or t["id"] in args.tasks.split(",")]
done = set()
if os.path.exists(args.out):
    for line in open(args.out, encoding="utf-8"):
        r = json.loads(line)
        done.add((r["task"], r["attempt"]))
        if r["success"]:
            done.add((r["task"], "ok"))


def run_once(task: dict, attempt: int) -> dict:
    run_name = f"{task['id']}_a{attempt}"
    env.reset(run_name)
    ds_id = env.register_dataset(f"{task['id']}_input", task["rows"])
    user = (f"需求：{task['prompt']}\n\n输入数据已注册为数据集，dataset id = {ds_id}。"
            "请在平台上完成这个数据处理 pipeline：创建、执行、确认输出满足需求，然后调用 finish。")
    registered = []

    def on_tool(name, a, result):
        if name == "register_operator" and not result.startswith("ERROR"):
            registered.append((a or {}).get("name"))

    agent = Agent(env, args.model, max_turns=args.max_turns, log_path=str(env.run_dir / "trajectory.jsonl"))
    try:
        res = agent.run(SYSTEM, user, on_tool=on_tool)
    except GatewayError as e:
        return {"task": task["id"], "infra_error": str(e)}
    fin = res.get("finished") or {}
    task_id = (fin.get("task_id") or "").strip()
    note = ""
    tasks_json = env.container.task_registry._read().get("tasks", {})
    if not task_id or task_id not in tasks_json:
        done_ids = [k for k, v in tasks_json.items() if v.get("status") == "completed"]
        if done_ids:
            note = f"finish task_id {task_id!r} unusable; used last completed execution"
            task_id = done_ids[-1]
    status, rows, sink = env.final_rows(task_id) if task_id else ("none", None, "no execution")
    ok, reason = (False, f"pipeline status={status}: {sink}") if rows is None else task["checker"](rows)
    ops_used = []
    rec = env.task_record(task_id) if task_id else None
    if rec:
        cfg = rec.get("pipeline_config") or {}
        cfg = cfg.get("config", cfg)
        ops_used = [o.get("name") for o in cfg.get("operators", [])]
    if ok and task["category"] == "newop" and not (set(registered) & set(ops_used)):
        ok, reason = False, f"output correct but no newly registered operator used (registered={registered}, ops={ops_used})"
    return {
        "task": task["id"], "category": task["category"], "model": args.model, "attempt": attempt,
        "success": ok, "reason": reason, "task_id": task_id, "note": note, "ops": ops_used,
        "registered_ops": registered, "executions": len(tasks_json),
        "agent_summary": (fin.get("summary") or "")[:500], **{k: v for k, v in res.items() if k != "finished"},
    }


with open(args.out, "a", encoding="utf-8") as out:
    for task in selected:
        if (task["id"], "ok") in done:
            continue
        for attempt in range(1, args.attempts + 1):
            if (task["id"], attempt) in done:
                continue
            r = run_once(task, attempt)
            if "infra_error" in r:  # not recorded: rerun later with the same command (resumes)
                print(f"[eval] {task['id']} a{attempt} INFRA ERROR {r['infra_error']}", flush=True)
                break
            out.write(json.dumps(r, ensure_ascii=False) + "\n")
            out.flush()
            print(f"[eval] {task['id']} a{attempt} success={r['success']} {r.get('elapsed_s')}s "
                  f"turns={r['turns']} calls={r['tool_calls']} ops={r['ops']} :: {r['reason'][:200]}", flush=True)
            if r["success"]:
                break
print("[eval] ALL DONE", flush=True)
