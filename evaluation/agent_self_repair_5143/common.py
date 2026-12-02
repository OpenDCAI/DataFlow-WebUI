"""Shared helpers for the 5.1.4.3 scripts: install a (possibly broken) pipeline the way
a saved pipeline exists in the registry, and execute it through the MCP tool."""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent_dev_cycle_5141"))


def install_pipeline(env, name: str, config: dict) -> str:
    """Write the pipeline straight into the registry (as an earlier save / hand edit would).

    ``create_pipeline`` runs static validation and would refuse several of the broken
    configs; the benchmark is about runtime failures of pipelines that already exist.
    """
    reg = env.container.pipeline_registry
    data = reg._read()
    pid = str(uuid.uuid4())
    now = reg.get_current_time()
    data.setdefault("pipelines", {})[pid] = {
        "id": pid, "name": name, "config": json.loads(json.dumps(config)), "tags": ["eval"],
        "created_at": now, "updated_at": now, "status": "queued"}
    reg._write(data)
    return pid


def execute(env, pipeline_id: str) -> tuple[str, str, str]:
    """Run execute_pipeline via the MCP tool path; return (task_id, status, error)."""
    text = env.call_tool("execute_pipeline", {"pipeline_id": pipeline_id})
    if text.startswith("ERROR"):
        return "", "error", text[:800]
    data = json.loads(text)["data"]
    out = data.get("output") or {}
    err = out.get("error") or ""
    if not err:
        for d in (out.get("operators_detail") or {}).values():
            if d.get("status") == "failed":
                err = d.get("error") or ""
    return data.get("task_id"), data.get("status"), str(err)[:800]
