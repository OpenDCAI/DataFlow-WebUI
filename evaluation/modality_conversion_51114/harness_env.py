"""Shared helpers: run DataFlow operators through the harness DAG engine.

Same pattern as the harness real-API end-to-end check: servings are registered
in a throwaway ServingRegistry (the API key is passed as a serving param, never
logged), datasets are registered from JSONL files and the DAG is executed by
``DataFlowEngine().run``.  Import this module *before* anything else from the
harness; it changes cwd/sys.path to ``mm-df-harness/backend``.

Required env: MM_API_BASE, MM_API_KEY (``source /data/hrm/claude-tmp/.mm_api_env``).
"""
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1] / "backend"
DATA = Path(os.environ.get("EVAL_DATA", "/data/hrm/eval-data/modality_conversion_51114"))
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

BASE = os.environ["MM_API_BASE"].rstrip("/")
KEY = os.environ["MM_API_KEY"]

_engine_state = {}


def init_harness(work: Path):
    """Point the harness caches at ``work`` and build fresh registries."""
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    os.chdir(BACKEND)
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    import app.core.config as cfg

    cfg.settings.CACHE_DIR = str(work / "cache")
    cfg.settings.DATAFLOW_CORE_DIR = str(work / "dataflow_core")
    (work / "dataflow_core" / "api_pipelines").mkdir(parents=True, exist_ok=True)

    from app.core.container import container
    from app.core.extension_loader import load_dataflow_extensions
    from app.services.dataset_registry import DatasetRegistry
    from app.services.serving_registry import ServingRegistry
    from app.services.task_registry import TaskRegistry

    load_dataflow_extensions()
    servings = ServingRegistry(path=str(work / "serving.yaml"))
    datasets = DatasetRegistry(path=str(work / "datasets.yaml"), scan=False)
    container.serving_registry = servings
    container.dataset_registry = datasets
    container.task_registry = TaskRegistry(path=str(work / "tasks.json"))
    # Operator-level image backends read their key from this env var.
    os.environ["DF_IMAGE_API_KEY"] = KEY
    _engine_state.update(work=work, servings=servings, datasets=datasets)
    return servings, datasets


def serving(name, cls, params):
    params = [{"name": k, "value": v} for k, v in params.items()]
    params.append({"name": "api_key", "value": KEY})
    return _engine_state["servings"]._set(name, cls, params)


def chat_serving(name, model, workers=4):
    return serving(name, "APILLMServing_request", {
        "api_url": f"{BASE}/v1/chat/completions", "model_name": model, "max_workers": workers})


def vlm_serving(name, model, workers=4):
    return serving(name, "APIVLMServing_openai", {
        "api_url": f"{BASE}/v1", "model_name": model, "max_workers": workers})


def asr_serving(name, model, language):
    return serving(name, "APIASRServing", {
        "api_url": f"{BASE}/v1/audio/transcriptions", "model_name": model, "language": language})


def dataset(name, rows):
    path = _engine_state["work"] / f"{name}.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return _engine_state["datasets"].add_or_update(
        {"name": name, "root": str(path), "pipeline": "eval_51114", "meta": {}})["id"]


def op(node_id, name, init=None, run=None):
    as_params = lambda d: [{"name": k, "value": v} for k, v in (d or {}).items()]
    return {"id": node_id, "name": name, "params": {"init": as_params(init), "run": as_params(run)}}


def execute(label, ds_id, operators, edges):
    from app.services.dataflow_engine import DataFlowEngine

    config = {"file_path": "", "input_dataset": {"id": ds_id}, "operators": operators, "edges": edges}
    task_id = f"{label}_{int(time.time())}"
    started = time.time()
    result = DataFlowEngine().run(pipeline_config=config, task_id=task_id)
    out = result.get("output", {})
    print(f"\n===== {label} status={result['status']} ({time.time() - started:.0f}s)", flush=True)
    if result["status"] != "completed":
        print("error:", str(out.get("error"))[:1500])
    nodes = {}
    for detail in out.get("operators_detail", {}).values():
        nodes[detail.get("node_id")] = detail
        print(f"  {str(detail.get('node_id')):>8} {detail['name']:<34} {detail['status']:<10} "
              f"in={detail.get('input_count')} out={detail.get('sample_count')} "
              f"rate={detail.get('conversion_rate')}", flush=True)
        if detail["status"] == "failed":
            print("    error:", str(detail.get("error"))[:800])
    return result, nodes


def rows_of(node):
    return [json.loads(line) for line in open(node["output_file"], encoding="utf-8")]


def node_summary(nodes):
    return {nid: {k: d.get(k) for k in ("name", "status", "input_count", "sample_count", "conversion_rate")}
            for nid, d in nodes.items()}


def dump(name, obj):
    path = RESULTS / name
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", path)
