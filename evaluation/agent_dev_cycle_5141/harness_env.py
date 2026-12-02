"""In-process DataFlow-Harness environment for scripted-agent evaluations.

Builds the real harness FastAPI router plus the real MCP whitelist
(``app.mcp_server.create_mcp_server``) against throwaway registries under a
work directory, so every tool call goes through exactly the same code path as
an MCP client hitting a running server (minus the JSON-RPC transport).

Nothing is written into the harness repository: registries, caches, the
operator cache (ops.*.json) and the register_operator extension root are all
redirected into ``work_dir``.

Must be imported with cwd = <harness>/backend (or that dir on sys.path).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

HARNESS_BACKEND = Path(os.environ.get("HARNESS_BACKEND", "/data/hrm/mm-df-harness/backend"))
if str(HARNESS_BACKEND) not in sys.path:
    sys.path.insert(0, str(HARNESS_BACKEND))


EXCLUDED_TOOLS = {"execute_pipeline_async"}


class HarnessEnv:
    def __init__(self, work_dir: str | Path, chat_model: str = "gpt-5.4-mini"):
        self.work = Path(work_dir).resolve()
        self.work.mkdir(parents=True, exist_ok=True)
        base = os.environ["MM_API_BASE"].rstrip("/")
        key = os.environ["MM_API_KEY"]

        import app.core.config as cfg
        s = cfg.settings
        s.CACHE_DIR = str(self.work / "cache")
        s.DATAFLOW_CORE_DIR = str(self.work / "dataflow_core")
        s.DATA_REGISTRY = str(self.work / "datasets.yaml")
        s.TASK_REGISTRY = str(self.work / "tasks.json")
        s.PIPELINE_REGISTRY = str(self.work / "pipelines.json")
        s.SERVING_REGISTRY = str(self.work / "serving.yaml")
        s.PREFERENCES_PATH = str(self.work / "prefs.json")
        (self.work / "dataflow_core" / "api_pipelines").mkdir(parents=True, exist_ok=True)

        # Redirect the operator cache and the register_operator target dir.
        import app.services.operator_registry as opreg
        import app.services.operator_registration as opregistration
        import app.core.extension_loader as extloader
        opreg.OPS_JSON_PATH = self.work / "ops.json"
        ext_root = self.work / "extensions"
        ext_root.mkdir(exist_ok=True)
        opregistration.EXTENSIONS_ROOT = str(ext_root)
        if str(ext_root) not in sys.path:
            sys.path.insert(0, str(ext_root))
        _orig_ensure = extloader._ensure_path

        def _ensure_path():
            _orig_ensure()
            if str(ext_root) not in sys.path:
                sys.path.insert(0, str(ext_root))
        extloader._ensure_path = _ensure_path
        extloader._EXTENSIONS_ROOT_EVAL = str(ext_root)

        from app.core.container import container
        from app.core.extension_loader import load_dataflow_extensions
        from app.services.dataset_registry import DatasetRegistry
        from app.services.operator_registry import OperatorRegistry
        from app.services.pipeline_registry import PipelineRegistry
        from app.services.prompt_registry import PromptRegistry
        from app.services.serving_registry import ServingRegistry
        from app.services.task_registry import TaskRegistry

        load_dataflow_extensions()
        container.operator_registry = OperatorRegistry()
        container.prompt_registry = PromptRegistry()
        self.container = container
        # endpoints/operators.py imported OPS_JSON_PATH by name
        import app.api.v1.endpoints.operators as opep
        opep.OPS_JSON_PATH = opreg.OPS_JSON_PATH
        self._ext_root = ext_root
        self._base, self._key, self._chat_model = base, key, chat_model
        self._builtin_ops = set(container.operator_registry.op_obj_map)
        self.reset("init")

        from fastapi import FastAPI
        import httpx
        from app.api.v1.handlers import install_exception_handlers
        from app.api.v1.router import api_router
        from app.mcp_server import create_mcp_server
        app = FastAPI(title="DataFlow Backend (eval)")
        app.include_router(api_router, prefix="/api/v1")
        install_exception_handlers(app)
        self.mcp = create_mcp_server(app)
        self.mcp._http_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://apiserver", timeout=900)
        self.app = app
        self.loop = asyncio.new_event_loop()

    def reset(self, name: str):
        """Fresh registries / cache for one run; drop operators registered by earlier runs."""
        import shutil
        import app.core.config as cfg
        from dataflow.utils.registry import OPERATOR_REGISTRY
        from app.services.dataset_registry import DatasetRegistry
        from app.services.pipeline_registry import PipelineRegistry
        from app.services.serving_registry import ServingRegistry
        from app.services.task_registry import TaskRegistry
        run = self.work / "runs" / name
        if run.exists():
            shutil.rmtree(run)
        run.mkdir(parents=True)
        s = cfg.settings
        s.CACHE_DIR = str(run / "cache")
        s.DATA_REGISTRY = str(run / "datasets.yaml")
        s.TASK_REGISTRY = str(run / "tasks.json")
        s.PIPELINE_REGISTRY = str(run / "pipelines.json")
        s.SERVING_REGISTRY = str(run / "serving.yaml")
        self.run_dir = run
        for op in list(OPERATOR_REGISTRY._obj_map):
            if op not in self._builtin_ops:
                OPERATOR_REGISTRY._obj_map.pop(op)
        if (self._ext_root / "user_ops").exists():
            shutil.rmtree(self._ext_root / "user_ops")
        for f in self._ext_root.glob(".registered_operators.json"):
            f.unlink()
        for k in [m for m in sys.modules if m == "user_ops" or m.startswith("user_ops.")]:
            sys.modules.pop(k)
        self.container.operator_registry.refresh()
        for f in self.work.glob("ops.*json"):
            f.unlink()
        c = self.container
        c.dataset_registry = DatasetRegistry(path=s.DATA_REGISTRY, scan=False)
        c.serving_registry = ServingRegistry(path=s.SERVING_REGISTRY)
        c.task_registry = TaskRegistry(path=s.TASK_REGISTRY)
        c.pipeline_registry = PipelineRegistry(path=s.PIPELINE_REGISTRY)
        self.chat_serving = c.serving_registry._set("chat", "APILLMServing_request", [
            {"name": "api_url", "value": f"{self._base}/v1/chat/completions"},
            {"name": "model_name", "value": self._chat_model},
            {"name": "max_workers", "value": 2},
            # gpt-5.4-mini on the gateway returns reasoning_content when temperature=0, which
            # DataFlow's serving wraps as "<think>..</think><answer>..</answer>" into the data
            # field; reasoning_effort=none (passed through **configs) turns that off.
            {"name": "reasoning_effort", "value": "none"},
            {"name": "api_key", "value": self._key}])

    # ---------------------------------------------------------------- data
    def register_dataset(self, name: str, rows: list[dict]) -> str:
        path = self.run_dir / "data" / f"{name}.jsonl"
        path.parent.mkdir(exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        return self.container.dataset_registry.add_or_update(
            {"name": name, "root": str(path), "pipeline": "eval", "meta": {}})["id"]

    # --------------------------------------------------------------- tools
    def openai_tools(self, names: list[str] | None = None) -> list[dict]:
        out = []
        for t in self.mcp.tools:
            if names and t.name not in names:
                continue
            # Async execution hands the job to a Ray worker process, which re-reads the
            # harness *default* settings (real registries / cache_local) instead of this
            # throwaway environment. The sync tool runs the same DataFlowEngine in-process.
            if t.name in EXCLUDED_TOOLS:
                continue
            out.append({"type": "function", "function": {
                "name": t.name, "description": (t.description or "")[:3000],
                "parameters": t.inputSchema or {"type": "object", "properties": {}}}})
        return out

    def call_tool(self, name: str, arguments: dict) -> str:
        """Invoke an MCP tool exactly as FastApiMCP would; errors come back as text."""
        if name in EXCLUDED_TOOLS:
            return f"ERROR: tool {name} is not available in this environment; use execute_pipeline."
        try:
            res = self.loop.run_until_complete(self.mcp._execute_api_tool(
                client=self.mcp._http_client, tool_name=name, arguments=arguments,
                operation_map=self.mcp.operation_map))
            return "\n".join(getattr(c, "text", str(c)) for c in res)
        except Exception as e:  # FastApiMCP turns HTTP 4xx/5xx into exceptions -> MCP isError
            return f"ERROR: {e}"

    # ------------------------------------------------------------ outputs
    def task_record(self, task_id: str) -> dict | None:
        return self.container.task_registry._read().get("tasks", {}).get(task_id)

    def final_rows(self, task_id: str) -> tuple[str, list[dict] | None, str]:
        """Return (status, rows of the sink node, note) for a task."""
        rec = self.task_record(task_id)
        if not rec:
            return "missing", None, "task not found"
        status = rec.get("status")
        out = rec.get("output", {}) or {}
        details = list((out.get("operators_detail") or {}).values())
        if status != "completed" or not details:
            return status or "unknown", None, str(out.get("error"))[:500]
        cfg = rec.get("pipeline_config") or {}
        cfg = cfg.get("config", cfg)
        edges = cfg.get("edges") or []
        sources = {e.get("source") for e in edges}
        sinks = [d for d in details if d.get("node_id") not in sources] or details
        sink = sorted(sinks, key=lambda d: d.get("index", 0))[-1]
        f = sink.get("output_file")
        if not f or not os.path.exists(f):
            # skipped node with empty input -> empty output
            return status, [], f"sink {sink.get('node_id')} has no output file ({sink.get('status')})"
        rows = [json.loads(l) for l in open(f, encoding="utf-8") if l.strip()]
        return status, rows, f"sink={sink.get('node_id')}:{sink.get('name')}"


def timer():
    t0 = time.time()
    return lambda: round(time.time() - t0, 2)
