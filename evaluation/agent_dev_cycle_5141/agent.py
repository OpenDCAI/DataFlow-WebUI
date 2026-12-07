"""A minimal scripted coding agent: an OpenAI-compatible chat model with
tool-calling over the harness MCP tools (see harness_env.HarnessEnv).

No human in the loop: the agent is told to never ask questions; it ends by
calling the local ``finish`` tool with the task_id of the execution whose
output is its deliverable (or ``give_up``).
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HARNESS_ROOT = Path(os.environ.get("HARNESS_ROOT", "/data/hrm/mm-df-harness"))
SKILLS = HARNESS_ROOT / "skills" / "canonical"
TOOL_RESULT_LIMIT = 8000  # chars of each tool result shown to the model

FINISH_TOOL = {"type": "function", "function": {
    "name": "finish",
    "description": "结束本次工作。task_id 填你认为满足需求的那次 execute_pipeline 的 task_id；"
                   "若确实无法完成，task_id 留空并在 summary 说明原因。",
    "parameters": {"type": "object", "properties": {
        "task_id": {"type": "string"}, "summary": {"type": "string"}},
        "required": ["summary"]}}}


def render_skill(rel: str) -> str:
    sys.path.insert(0, str(HARNESS_ROOT / "installers" / "lib"))
    from render import render, collapse_blank_runs  # harness's own skill renderer
    ctx = {"mcp": "yes", "profile": "harness", "agent": "codex",
           "slash_commands": "no", "structured_questions": "no"}
    text = (SKILLS / rel).read_text(encoding="utf-8")
    return collapse_blank_runs(render(text, ctx))


def system_prompt(include_builder: bool = True) -> str:
    parts = [
        "你是一个在 DataFlow-Harness 平台上工作的数据工程 agent，通过 MCP 工具操作平台（工具即平台 API）。\n"
        "工作方式：全自动、无人值守——不要向用户提问，也不要等待确认；需要的信息都通过工具获取。"
        "LLM serving 已经由用户在平台配置好（用 list_serving 查 id）。你的交付物是：在平台上创建 pipeline 并"
        "通过 execute_pipeline 成功执行、且输出满足需求；完成后调用 finish(task_id=...)。"
        "不需要输出 Python 代码文件，Stage 1/Stage 2 的文字说明可以极简。",
        "# Skill: generating-dataflow-pipeline\n" + render_skill("generating-dataflow-pipeline/SKILL.md"),
    ]
    if include_builder:
        parts += [
            "# Skill: dataflow-operator-builder（MCP 模式下只需要 Step 0 复用检查与 Step 6.5 register_operator；"
            "本环境不能运行 build_operator_artifacts.py 脚本，直接按下面的模板手写算子源码再注册）\n"
            + render_skill("dataflow-operator-builder/SKILL.md"),
            "## references/operator-contract.md\n" + render_skill("dataflow-operator-builder/references/operator-contract.md"),
            "## references/registration-via-mcp.md\n" + render_skill("dataflow-operator-builder/references/registration-via-mcp.md"),
            "## assets/templates/operators/generate_operator.py.tmpl（[[IF_USES_LLM]] 等为模板分支）\n```python\n"
            + (SKILLS / "dataflow-operator-builder/assets/templates/operators/generate_operator.py.tmpl").read_text(encoding="utf-8")
            + "\n```",
        ]
    return "\n\n".join(parts)


class GatewayError(RuntimeError):
    pass


class Agent:
    def __init__(self, env, model: str, max_turns: int = 40, log_path: str | None = None):
        from openai import OpenAI
        self.env = env
        self.model = model
        self.max_turns = max_turns
        self.client = OpenAI(base_url=os.environ["MM_API_BASE"].rstrip("/") + "/v1",
                             api_key=os.environ["MM_API_KEY"], timeout=300, max_retries=4)
        self.tools = env.openai_tools() + [FINISH_TOOL]
        self.log_path = log_path
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}
        self.llm_seconds = 0.0
        self.tool_seconds = 0.0
        self.gateway_glitches = 0
        self.infra_wait = 0.0  # seconds lost to gateway faults (excluded from elapsed_s)

    def _log(self, event: dict):
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def _chat(self, messages):
        last_error = ""
        for attempt in range(8):
            try:
                t = time.time()
                r = self.client.chat.completions.create(
                    model=self.model, messages=messages, tools=self.tools, tool_choice="auto",
                    # OpenAI's default is already True; sent explicitly because one gateway
                    # route for gpt-5.4-mini drops tools+system prompt unless it is present.
                    parallel_tool_calls=True)
                self.llm_seconds += time.time() - t
                if r.usage:
                    self.usage["prompt_tokens"] += r.usage.prompt_tokens or 0
                    self.usage["completion_tokens"] += r.usage.completion_tokens or 0
                # Gateway glitch seen on 2026-12-02: some routes silently drop `tools` and the
                # system prompt (prompt_tokens ~5 instead of ~15k). That is an infrastructure
                # fault, not an agent decision: retry, and give up as GatewayError if persistent.
                if r.usage and (r.usage.prompt_tokens or 0) < 1000 and not r.choices[0].message.tool_calls:
                    self.gateway_glitches += 1
                    self._log({"type": "gateway_dropped_tools", "prompt_tokens": r.usage.prompt_tokens})
                    wait = 30 * (attempt + 1)
                    self.infra_wait += wait + (time.time() - t)
                    time.sleep(wait)
                    continue
                return r.choices[0].message
            except Exception as e:  # gateway 503, quota exhausted, etc.
                last_error = str(e)[:300]
                self._log({"type": "llm_error", "error": last_error})
                self.infra_wait += 5 * (attempt + 1)
                time.sleep(5 * (attempt + 1))
        # Surface the actual cause: an exhausted API quota and a dropped-tools route
        # both ended up as the same opaque message, which cost real debugging time.
        detail = f"; last error: {last_error}" if last_error else "; tools/system prompt dropped by the gateway"
        raise GatewayError("LLM call failed repeatedly" + detail)

    def run(self, system: str, user: str, on_tool=None) -> dict:
        t0 = time.time()
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        calls, turns, finished = [], 0, None
        nudged = False
        while turns < self.max_turns and finished is None:
            turns += 1
            msg = self._chat(messages)
            entry = {"role": "assistant", "content": msg.content or ""}
            if msg.tool_calls:
                entry["tool_calls"] = [{"id": c.id, "type": "function", "function": {
                    "name": c.function.name, "arguments": c.function.arguments}} for c in msg.tool_calls]
            messages.append(entry)
            self._log({"type": "assistant", "turn": turns, "content": (msg.content or "")[:2000],
                       "tool_calls": [(c.function.name, c.function.arguments[:3000]) for c in msg.tool_calls or []]})
            if not msg.tool_calls:
                if nudged:
                    finished = {"task_id": "", "summary": "agent stopped without finish"}
                    break
                nudged = True
                messages.append({"role": "user", "content": "（自动消息）没有人会回复你。请继续用工具完成任务，完成后调用 finish。"})
                continue
            for c in msg.tool_calls:
                name = c.function.name
                try:
                    args = json.loads(c.function.arguments or "{}")
                except json.JSONDecodeError as e:
                    args, result = None, f"ERROR: arguments are not valid JSON: {e}"
                ts = time.time()
                if args is None:
                    pass
                elif name == "finish":
                    finished = args
                    result = "OK"
                else:
                    result = self.env.call_tool(name, args)
                self.tool_seconds += time.time() - ts
                calls.append({"name": name, "seconds": round(time.time() - ts, 2),
                              "error": result.startswith("ERROR")})
                if on_tool:
                    on_tool(name, args, result)
                self._log({"type": "tool", "name": name, "result": result[:3000]})
                if len(result) > TOOL_RESULT_LIMIT:
                    result = result[:TOOL_RESULT_LIMIT] + f"\n...[truncated {len(result) - TOOL_RESULT_LIMIT} chars]"
                messages.append({"role": "tool", "tool_call_id": c.id, "content": result})
        return {
            "finished": finished, "turns": turns, "tool_calls": len(calls),
            "tool_call_names": [c["name"] for c in calls],
            "tool_errors": sum(c["error"] for c in calls),
            "elapsed_s": round(time.time() - t0 - self.infra_wait, 1),
            "elapsed_raw_s": round(time.time() - t0, 1), "infra_wait_s": round(self.infra_wait, 1),
            "llm_s": round(self.llm_seconds, 1), "tool_s": round(self.tool_seconds, 1),
            "usage": dict(self.usage), "gateway_glitches": self.gateway_glitches,
        }
