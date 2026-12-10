"""Run the multimodal long-chain fusion pipeline through the harness DAG engine.

Usage (MM_API_BASE / MM_API_KEY exported):
    cd /data/hrm/mm-df-harness/backend
    python ../evaluation/long_chain_fusion_51114/run_pipeline.py <work_dir> [limit]

DAG (both roots read the same dataset):
    describe (PromptedVQAGenerator, VLM: image -> text) ----\
                                                             >-- fuse (FormatStrPromptedGenerator) -- verify (PandasOperator)
    baseline (FormatStrPromptedGenerator, text only) -------/
"""
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "backend"))  # harness backend (app.*)
from prompts import BASELINE_TEMPLATE, DESCRIBE_PROMPT, FUSION_TEMPLATE, VERIFY_FN  # noqa: E402

BASE = os.environ["MM_API_BASE"].rstrip("/")
KEY = os.environ["MM_API_KEY"]
WORK = Path(sys.argv[1]).resolve()
LIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else 0
DATA = Path(os.environ.get("LCF_DATA", "/data/hrm/eval-data/long_chain_fusion_51114"))
ANSWER_MODEL = os.environ.get("LCF_ANSWER_MODEL", "gpt-5.4-mini")
VLM_MODEL = os.environ.get("LCF_VLM_MODEL", "gpt-5.4-mini")
WORK.mkdir(parents=True, exist_ok=True)

import app.core.config as cfg  # noqa: E402

cfg.settings.CACHE_DIR = str(WORK / "cache")
cfg.settings.DATAFLOW_CORE_DIR = str(WORK / "dataflow_core")
(WORK / "dataflow_core" / "api_pipelines").mkdir(parents=True, exist_ok=True)

from app.core.container import container  # noqa: E402
from app.core.extension_loader import load_dataflow_extensions  # noqa: E402
from app.services.dataflow_engine import DataFlowEngine  # noqa: E402
from app.services.dataset_registry import DatasetRegistry  # noqa: E402
from app.services.serving_registry import ServingRegistry  # noqa: E402
from app.services.task_registry import TaskRegistry  # noqa: E402

load_dataflow_extensions()
servings = ServingRegistry(path=str(WORK / "serving.yaml"))
datasets = DatasetRegistry(path=str(WORK / "datasets.yaml"), scan=False)
container.serving_registry = servings
container.dataset_registry = datasets
container.task_registry = TaskRegistry(path=str(WORK / "tasks.json"))

KEYP = {"name": "api_key", "value": KEY}
CHAT = servings._set("answerer", "APILLMServing_request", [
    {"name": "api_url", "value": f"{BASE}/v1/chat/completions"},
    {"name": "model_name", "value": ANSWER_MODEL},
    {"name": "max_workers", "value": 4}, KEYP])
VLM = servings._set("describer", "APIVLMServing_openai", [
    {"name": "api_url", "value": f"{BASE}/v1"},
    {"name": "model_name", "value": VLM_MODEL},
    {"name": "max_workers", "value": 4}, KEYP])

rows = [json.loads(l) for l in open(DATA / "scienceqa_img_sample.jsonl", encoding="utf-8")]
if LIMIT:
    rows = rows[:LIMIT]
ds_path = WORK / "scienceqa_img.jsonl"
ds_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
ds_id = datasets.add_or_update({"name": "scienceqa_img", "root": str(ds_path),
                                "pipeline": "long_chain_fusion", "meta": {}})["id"]


def op(node_id, name, init=None, run=None):
    as_params = lambda d: [{"name": k, "value": v} for k, v in (d or {}).items()]
    return {"id": node_id, "name": name, "params": {"init": as_params(init), "run": as_params(run)}}


TEXT_KEYS = {"question": "question", "hint": "hint", "options": "options"}
operators = [
    op("describe", "PromptedVQAGenerator", {"llm_serving": VLM, "system_prompt": DESCRIBE_PROMPT},
       {"input_key": "image_path", "output_key": "image_desc"}),
    op("baseline", "FormatStrPromptedGenerator",
       {"llm_serving": CHAT, "system_prompt": "You are a careful science tutor.",
        "prompt_template": {"cls_name": "FormatStrPrompt", "f_str_template": BASELINE_TEMPLATE}},
       {"output_key": "baseline_response", "input_keys": TEXT_KEYS}),
    op("fuse", "FormatStrPromptedGenerator",
       {"llm_serving": CHAT, "system_prompt": "You are a careful science tutor.",
        "prompt_template": {"cls_name": "FormatStrPrompt", "f_str_template": FUSION_TEMPLATE}},
       {"output_key": "fusion_response", "input_keys": {**TEXT_KEYS, "image_desc": "image_desc"}}),
    op("verify", "PandasOperator", {"process_fn": [VERIFY_FN]}),
]
operators[2]["merge_key"] = "id"
edges = [{"source": "describe", "target": "fuse"}, {"source": "baseline", "target": "fuse"},
         {"source": "fuse", "target": "verify"}]

config = {"file_path": "", "input_dataset": {"id": ds_id}, "operators": operators, "edges": edges}
task_id = f"lcf51114_{int(time.time())}"
started = time.time()
result = DataFlowEngine().run(pipeline_config=config, task_id=task_id)
elapsed = time.time() - started
out = result.get("output", {})
print(f"\n===== status={result['status']} ({elapsed:.0f}s) rows={len(rows)}", flush=True)
if result["status"] != "completed":
    print("error:", str(out.get("error"))[:2000])

nodes = []
for detail in out.get("operators_detail", {}).values():
    nodes.append({k: detail.get(k) for k in ("node_id", "name", "status", "input_count", "sample_count",
                                             "conversion_rate", "output_file")})
    print(f"  {str(detail.get('node_id')):>9} {detail['name']:<28} {detail['status']:<10} "
          f"in={detail.get('input_count')} out={detail.get('sample_count')} rate={detail.get('conversion_rate')}")
    if detail["status"] == "failed":
        print("    error:", str(detail.get("error"))[:1500])
(WORK / "run_summary.json").write_text(json.dumps({
    "task_id": task_id, "status": result["status"], "elapsed_s": round(elapsed, 1), "n_rows": len(rows),
    "answer_model": ANSWER_MODEL, "vlm_model": VLM_MODEL, "nodes": nodes}, ensure_ascii=False, indent=2))
print("summary ->", WORK / "run_summary.json")
