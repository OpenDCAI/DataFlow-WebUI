"""Round 2 (5.1.1.1.4 metric 2): caption MSVD videos with the platform operator VideoCaptionGenerator.

Runs VideoCaptionGenerator (vlm_serving = APIVLMServing_openai on the OpenAI-compatible gateway,
gpt-5.4-mini, 8 uniformly sampled frames per video) through the DataFlow-Harness DAG engine.
The gateway occasionally drops the images and the model then says it cannot see any frames;
such replies, empty replies and replies without >= 2 usable sentences (caption_text.is_bad) are
detected and only those rows are re-run (up to MAX_ROUNDS).  Raw replies are saved unchanged;
caption_text.caption_sentences strips leaked code-interpreter text at scoring time.
Output: results/round2_captions_msvd_<split>.json  {video_id: caption_text}

Usage (cwd = mm-df-harness/backend; MM_API_BASE / MM_API_KEY exported):
    python ../evaluation/cross_modal_retrieval_51114/run_captions.py <val|test> [limit]
"""
import json
import os
import sys
import time
from pathlib import Path

SPLIT = sys.argv[1]
LIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else None
HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_ROOT", "/data/hrm/eval-data/cross_modal_retrieval_51114"))
WORK = Path(os.environ.get("WORK_ROOT", DATA / "work")) / f"round2_captions_{SPLIT}"
VLM_MODEL = os.environ.get("VLM_MODEL", "gpt-5.4-mini")
MAX_ROUNDS = 3
OUT = HERE / "results" / f"round2_captions_msvd_{SPLIT}.json"
PROMPT = (HERE / "caption_prompt.txt").read_text().strip()
WORK.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(HERE.parent.parent / "backend"))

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
VLM = servings._set("vlm", "APIVLMServing_openai", [
    {"name": "api_url", "value": os.environ["MM_API_BASE"].rstrip("/") + "/v1"},
    {"name": "model_name", "value": VLM_MODEL},
    {"name": "max_workers", "value": 8},
    {"name": "api_key", "value": os.environ["MM_API_KEY"]}])

sys.path.insert(0, str(HERE))
from caption_text import has_code_leak, is_bad as bad  # noqa: E402


def run_round(name, rows):
    path = WORK / f"{name}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    ds = datasets.add_or_update({"name": name, "root": str(path), "pipeline": "eval_51114_r2", "meta": {}})["id"]
    node = {"id": "caption", "name": "VideoCaptionGenerator",
            "params": {"init": [{"name": "vlm_serving", "value": VLM}, {"name": "prompt", "value": PROMPT},
                                {"name": "num_frames", "value": 8}],
                       "run": [{"name": "input_video_key", "value": "video"},
                               {"name": "output_key", "value": "gen_caption"}]}}
    config = {"file_path": "", "input_dataset": {"id": ds}, "operators": [node], "edges": []}
    result = DataFlowEngine().run(pipeline_config=config, task_id=f"{name}_{int(time.time())}")
    out = result.get("output", {})
    if result["status"] != "completed":
        raise SystemExit(f"pipeline failed: {str(out.get('error'))[:2000]}")
    detail = next(iter(out["operators_detail"].values()))
    return {r["video_id"]: r.get("gen_caption") for r in map(json.loads, open(detail["output_file"]))}


meta = json.loads((DATA / "msvd" / f"msvd_{SPLIT}.json").read_text())[:LIMIT]
rows = [{"id": m["video_id"], "video_id": m["video_id"],
         "video": str(DATA / "msvd" / "YouTubeClips" / m["video"])} for m in meta]
caps = json.loads(OUT.read_text()) if OUT.exists() else {}
calls, history = 0, []
for rnd in range(MAX_ROUNDS):
    todo = [r for r in rows if bad(caps.get(r["video_id"]))]
    if not todo:
        break
    started = time.time()
    got = run_round(f"msvd_{SPLIT}_r{rnd}", todo)
    calls += len(todo)
    for v, c in got.items():
        if not bad(c) or bad(caps.get(v)):
            caps[v] = c
    nbad = sum(bad(caps.get(r["video_id"])) for r in rows)
    history.append({"round": rnd, "requests": len(todo), "still_bad": nbad, "seconds": round(time.time() - started)})
    print(history[-1], flush=True)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({r["video_id"]: caps.get(r["video_id"]) for r in rows}, ensure_ascii=False, indent=1))
log = WORK / "calls.jsonl"
with open(log, "a") as f:
    f.write(json.dumps({"split": SPLIT, "model": VLM_MODEL, "requests_this_run": calls, "rounds": history,
                        "code_leak_rows": sum(has_code_leak(caps.get(r["video_id"])) for r in rows)}) + "\n")
print("saved", OUT, "requests", calls)
