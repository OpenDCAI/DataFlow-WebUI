"""5.1.4.2 行业案例评测驱动。

对每个案例：全新的临时 registries + 已注册的 chat serving，把中文需求交给脚本 agent
（复用 evaluation/agent_dev_cycle_5141 的 harness_env.py / agent.py），
由 agent 自行检索算子库、必要时写新算子并通过 register_operator 注册、组 pipeline 并执行；
最后用案例自带的检查器核对 agent 交付的那次执行的输出。

复用案例（kind="reuse"）：先把前一个案例中 agent 生成并注册过的算子源码重新注册进本次的临时算子库
（模拟「中央算子库里已经有这个算子」），再把第二个需求交给 agent，要求它复用而不是重写。

用法（cwd = harness backend，已 source .mm_api_env）：
  python run_cases.py --model gpt-5.4-mini --cases F1,M1 --out results/raw_<model>_A.jsonl
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CYCLE_DIR = HERE.parent / "agent_dev_cycle_5141"  # 复用 5.1.4.1 的 harness 环境与 agent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(CYCLE_DIR))

ap = argparse.ArgumentParser()
ap.add_argument("--model", default="gpt-5.4-mini")
ap.add_argument("--cases", default="")
ap.add_argument("--attempts", type=int, default=2)
ap.add_argument("--max-turns", type=int, default=40)
ap.add_argument("--work", default="/data/hrm/eval-data/industry_cases_5142/work")
ap.add_argument("--out", required=True)
args = ap.parse_args()

from harness_env import HarnessEnv  # noqa: E402
import agent as agent_mod  # noqa: E402
from agent import Agent, GatewayError, system_prompt  # noqa: E402
from cases import CASES, BY_ID  # noqa: E402

# 5.1.4.1 的 agent 包装层默认把每个工具结果截断到 8000 字符。本评测里 list_operators
# 返回的 core_text 分类（含完整参数签名）约 16.7KB，而**新注册的算子排在列表末尾**，
# 会正好落在截断之外——agent 因此「看不见」算子库里已有的自定义算子，复用案例会被误判为失败。
# 真实 MCP 客户端（如 Claude Code）不做这种截断，所以这里把上限调大，保证检索是公平的。
agent_mod.TOOL_RESULT_LIMIT = 40000

OPS_DIR = HERE / "results" / "generated_operators"
OPS_DIR.mkdir(parents=True, exist_ok=True)
OPS_INDEX = HERE / "results" / "generated_ops.json"


# ------------------------------------------------------------------ 算子契约核查
def contract_report(name: str, code: str) -> dict:
    """静态核查注册的算子是否满足算子契约，并抽出 init/run 签名供报告使用。"""
    rep = {"name": name, "parse_ok": False, "subclasses_operator_abc": False,
           "has_registry_decorator": False, "get_desc_zh": False, "get_desc_en": False,
           "get_desc_fallback": False, "init_signature": None, "run_signature": None,
           "run_has_input_param": False, "run_has_output_param": False,
           "reads_storage": False, "writes_storage": False}
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return rep
    rep["parse_ok"] = True
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name), None)
    if cls is None:
        return rep
    rep["subclasses_operator_abc"] = any(
        (isinstance(b, ast.Name) and b.id == "OperatorABC") or
        (isinstance(b, ast.Attribute) and b.attr == "OperatorABC") for b in cls.bases)
    rep["has_registry_decorator"] = any(
        "OPERATOR_REGISTRY.register" in ast.unparse(d) for d in cls.decorator_list)
    for fn in [n for n in cls.body if isinstance(n, ast.FunctionDef)]:
        sig = f"{fn.name}({', '.join(ast.unparse(a) for a in fn.args.args if a.arg != 'self')}"
        defaults = fn.args.defaults
        if defaults:  # 把默认值附在签名后面，便于评审看清可配置项
            named = [a.arg for a in fn.args.args][-len(defaults):]
            sig += "".join("" for _ in named)
        sig += ")"
        if fn.name == "__init__":
            rep["init_signature"] = sig
        elif fn.name == "run":
            rep["run_signature"] = sig
            params = [a.arg for a in fn.args.args if a.arg not in ("self", "storage")]
            rep["run_has_input_param"] = any(p.startswith("input_") for p in params)
            rep["run_has_output_param"] = any(p.startswith("output_") for p in params)
            body = ast.unparse(fn)
            rep["reads_storage"] = "storage.read" in body
            rep["writes_storage"] = "storage.write" in body
        elif fn.name == "get_desc":
            body = ast.unparse(fn)
            rep["get_desc_zh"] = '"zh"' in body or "'zh'" in body
            rep["get_desc_en"] = '"en"' in body or "'en'" in body
            rep["get_desc_fallback"] = "return" in body
    if rep["init_signature"] is None:
        rep["init_signature"] = "__init__(self)  # 使用默认构造"
    rep["contract_ok"] = all([
        rep["parse_ok"], rep["subclasses_operator_abc"], rep["has_registry_decorator"],
        rep["get_desc_zh"], rep["get_desc_en"], rep["reads_storage"], rep["writes_storage"]])
    return rep


def load_index() -> dict:
    if OPS_INDEX.exists():
        return json.loads(OPS_INDEX.read_text(encoding="utf-8"))
    return {}


def save_index(idx: dict):
    OPS_INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


# ------------------------------------------------------------------ 环境
t_init = time.time()
env = HarnessEnv(Path(args.work) / f"{args.model}_{os.getpid()}")
print(f"[eval] env ready in {time.time() - t_init:.0f}s", flush=True)
SYSTEM = system_prompt(include_builder=True)
selected = [c for c in CASES if not args.cases or c["id"] in args.cases.split(",")]

done = set()
if os.path.exists(args.out):
    for line in open(args.out, encoding="utf-8"):
        r = json.loads(line)
        done.add((r["case"], r["attempt"]))
        if r["success"]:
            done.add((r["case"], "ok"))


def tool_ok(result: str) -> bool:
    """MCP 工具是否真的成功。

    注意：harness 的 400 响应体是 {"success": false, "code": 40000, ...}，经 FastApiMCP
    返回时并不以 "ERROR" 开头，所以不能只看前缀（否则会把被拒绝的注册当成成功）。
    """
    if not result or result.startswith("ERROR"):
        return False
    try:
        return bool(json.loads(result).get("success"))
    except Exception:
        return False


def preregister(entry: dict) -> tuple[str, str, bool]:
    """把前一个案例生成的算子重新注册进本次临时算子库，模拟中央算子库里已有该算子。"""
    res = env.call_tool("register_operator", {
        "name": entry["name"], "code": entry["code"],
        "extension_package": entry.get("extension_package") or "user_ops",
        "module_path": entry["module_path"], "overwrite": True})
    return entry["name"], res, tool_ok(res)


def run_once(case: dict, attempt: int) -> dict:
    cid = case["id"]
    env.reset(f"{cid}_a{attempt}")
    prereg_name, prereg_note = None, ""
    if case["kind"] == "reuse":
        idx = load_index()
        entry = idx.get(case["reuse_of"])
        if not entry:
            return {"case": cid, "infra_error": f"no stored operator for {case['reuse_of']}; run it first"}
        prereg_name, res, ok_reg = preregister(entry)
        if not ok_reg:
            return {"case": cid, "infra_error": f"pre-registration of {prereg_name} failed: {res[:300]}"}
        prereg_note = f"pre-registered {prereg_name} (from case {case['reuse_of']})"
        print(f"[eval] {cid}: {prereg_note}", flush=True)

    ds_id = env.register_dataset(f"{cid}_input", case["rows"])
    user = (f"需求：{case['prompt']}\n\n输入数据已注册为数据集，dataset id = {ds_id}。"
            "请在平台上完成这个数据处理 pipeline：创建、执行、确认输出满足需求，然后调用 finish。")

    registered: list[dict] = []   # 只记录真正注册成功的；同名重复注册保留最后一次（最终生效的源码）
    rejected: list[str] = []      # 被平台拒绝的注册尝试（算子契约/安全检查不通过）

    def on_tool(name, a, result):
        if name != "register_operator":
            return
        a = a or {}
        if not tool_ok(result):
            rejected.append(a.get("name") or "?")
            return
        entry = {"name": a.get("name"), "code": a.get("code") or "",
                 "module_path": a.get("module_path"),
                 "extension_package": a.get("extension_package") or "user_ops"}
        for i, r in enumerate(registered):
            if r["name"] == entry["name"]:
                registered[i] = entry
                return
        registered.append(entry)

    agent = Agent(env, args.model, max_turns=args.max_turns, log_path=str(env.run_dir / "trajectory.jsonl"))
    try:
        res = agent.run(SYSTEM, user, on_tool=on_tool)
    except GatewayError as e:
        return {"case": cid, "infra_error": str(e)}

    fin = res.get("finished") or {}
    task_id = (fin.get("task_id") or "").strip()
    note = prereg_note
    tasks_json = env.container.task_registry._read().get("tasks", {})
    if not task_id or task_id not in tasks_json:
        done_ids = [k for k, v in tasks_json.items() if v.get("status") == "completed"]
        if done_ids:
            note = (note + "; " if note else "") + f"finish task_id {task_id!r} unusable; used last completed execution"
            task_id = done_ids[-1]
    status, rows, sink = env.final_rows(task_id) if task_id else ("none", None, "no execution")
    ok, reason = (False, f"pipeline status={status}: {sink}") if rows is None else case["checker"](rows)

    ops_used, rec = [], (env.task_record(task_id) if task_id else None)
    if rec:
        cfg = rec.get("pipeline_config") or {}
        cfg = cfg.get("config", cfg)
        ops_used = [o.get("name") for o in cfg.get("operators", [])]
    new_names = [r["name"] for r in registered]
    new_used = sorted(set(new_names) & set(ops_used))
    builtin_used = sorted(set(ops_used) & set(env._builtin_ops))

    # 契约核查 + 注册后确实出现在算子库里（get_operator_detail_by_name 能查到）
    contracts = []
    for r in registered:
        c = contract_report(r["name"], r["code"])
        detail = env.call_tool("get_operator_detail_by_name", {"op_name": r["name"]})
        c["listed_after_registration"] = tool_ok(detail)
        c["module_path"] = r["module_path"]
        c["used_in_pipeline"] = r["name"] in ops_used
        contracts.append(c)

    reuse_ok, dup_ops = None, []
    if case["kind"] == "new":
        if ok and not new_used:
            ok, reason = False, (f"output correct but no newly registered operator used "
                                 f"(registered={new_names}, pipeline ops={ops_used})")
    else:
        markers = case.get("dup_markers") or ()
        dup_ops = [r["name"] for r in registered
                   if markers and all(m in (r["code"] or "") for m in markers)]
        reuse_ok = (prereg_name in ops_used) and not dup_ops
        if ok and not reuse_ok:
            ok, reason = False, (f"output correct but reuse failed: pre-registered {prereg_name} "
                                 f"{'used' if prereg_name in ops_used else 'NOT used'}; "
                                 f"near-duplicate new operators={dup_ops}; pipeline ops={ops_used}")

    # 成功的 new 案例：保存算子源码，供复用案例预注册与 README 展示
    if ok and case["kind"] == "new" and new_used:
        entry = next(r for r in registered if r["name"] in new_used)
        idx = load_index()
        idx[cid] = {**entry, "case": cid, "industry": case["industry"],
                    "contract": next(c for c in contracts if c["name"] == entry["name"])}
        save_index(idx)
        (OPS_DIR / f"{cid}_{entry['name']}.py").write_text(
            f"# 由 agent 在案例 {cid}（{case['industry']}）中自动生成并通过 register_operator 注册\n"
            f"# module_path = {entry['module_path']}, extension_package = {entry['extension_package']}\n"
            f"# 本文件仅用于评审查看，未纳入算子仓代码\n" + (entry["code"] or ""), encoding="utf-8")

    return {
        "case": cid, "industry": case["industry"], "kind": case["kind"], "model": args.model,
        "attempt": attempt, "success": ok, "reason": reason, "task_id": task_id, "note": note,
        "ops_in_pipeline": ops_used, "registered_ops": new_names, "new_ops_used": new_used,
        "rejected_registrations": rejected,
        "builtin_ops_reused": builtin_used, "n_builtin_reused": len(builtin_used),
        "preregistered_op": prereg_name, "reuse_ok": reuse_ok, "duplicate_ops": dup_ops,
        "contracts": contracts, "executions": len(tasks_json),
        "agent_summary": (fin.get("summary") or "")[:500],
        **{k: v for k, v in res.items() if k != "finished"},
    }


with open(args.out, "a", encoding="utf-8") as out:
    for case in selected:
        if (case["id"], "ok") in done:
            continue
        for attempt in range(1, args.attempts + 1):
            if (case["id"], attempt) in done:
                continue
            r = run_once(case, attempt)
            if "infra_error" in r:  # 不记录，稍后用同一条命令续跑
                print(f"[eval] {case['id']} a{attempt} INFRA ERROR {r['infra_error']}", flush=True)
                break
            out.write(json.dumps(r, ensure_ascii=False) + "\n")
            out.flush()
            print(f"[eval] {case['id']} a{attempt} success={r['success']} {r.get('elapsed_s')}s "
                  f"turns={r['turns']} calls={r['tool_calls']} new={r['new_ops_used']} "
                  f"builtin={r['builtin_ops_reused']} :: {r['reason'][:160]}", flush=True)
            if r["success"]:
                break
print("[eval] ALL DONE", flush=True)
