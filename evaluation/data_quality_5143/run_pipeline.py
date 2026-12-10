"""Run the DataFlow cleaning pipeline on one split THROUGH THE HARNESS ENGINE.

Pattern follows /data/hrm/claude-tmp/real_e2e.py: register a throwaway serving +
dataset in the harness registries, build a DAG of DataFlow operators and execute it
with ``DataFlowEngine().run``; per-node input/output counts and conversion_rate
come from ``operators_detail``.

Only ``id`` and ``text`` are given to the pipeline (labels are never visible to it).

Usage (cwd = mm-df-harness/backend, MM_API_BASE / MM_API_KEY exported):
    python ../evaluation/data_quality_5143/run_pipeline.py <split: dev|test|all> [config.json]
"""
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DQ_DATA_DIR", "/data/hrm/eval-data/data_quality_5143"))
SPLIT = sys.argv[1]
CFG_PATH = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "pipeline_config.json"
CFG = json.loads(CFG_PATH.read_text(encoding="utf-8"))
TAG = os.environ.get("DQ_TAG", CFG.get("tag", "final"))
WORK = DATA_DIR / f"run_{SPLIT}_{TAG}"
WORK.mkdir(parents=True, exist_ok=True)
BASE = os.environ["MM_API_BASE"].rstrip("/")
KEY = os.environ["MM_API_KEY"]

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

CHAT = servings._set("chat", "APILLMServing_request", [
    {"name": "api_url", "value": f"{BASE}/v1/chat/completions"},
    {"name": "model_name", "value": CFG["llm_model"]},
    {"name": "max_workers", "value": CFG.get("max_workers", 8)},
    {"name": "api_key", "value": KEY}] + [{"name": k, "value": v} for k, v in CFG.get("serving_extra", {}).items()])

# DataFlow's API serving wraps a reply as "<think>{reasoning}</think>\n<answer>{content}</answer>"
# whenever the gateway returns reasoning_content (observed for ~1/3 of gpt-5.4-mini replies).
# For a refiner that writes text back into the data this is contamination, so the pipeline
# unwraps it with a PandasOperator node (harness dynamic-code param) right after the refiner.
UNWRAP = (
    "def unwrap_reasoning(df):\n"
    "    import re\n"
    "    def f(t):\n"
    "        if not isinstance(t, str):\n"
    "            return t\n"
    "        t = re.sub(r'<think>.*?</think>\\s*', '', t, flags=re.S)\n"
    "        m = re.fullmatch(r'\\s*<answer>(.*)</answer>\\s*', t, flags=re.S)\n"
    "        return (m.group(1) if m else t).strip()\n"
    "    df = df.copy()\n"
    "    df['text'] = df['text'].map(f)\n"
    "    return df\n")


def op(node_id, name, init=None, run=None):
    as_params = lambda d: [{"name": k, "value": v} for k, v in (d or {}).items()]
    return {"id": node_id, "name": name, "params": {"init": as_params(init), "run": as_params(run)}}


rows = [json.loads(line) for line in open(DATA_DIR / "labelled.jsonl", encoding="utf-8")]
if SPLIT != "all":
    rows = [r for r in rows if r["split"] == SPLIT]
inp = [{"id": r["id"], "text": r["text"]} for r in rows]  # no labels
ds_path = WORK / "input.jsonl"
ds_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in inp) + "\n", encoding="utf-8")
ds_id = datasets.add_or_update({"name": f"dq5143_{SPLIT}", "root": str(ds_path), "pipeline": "dq5143", "meta": {}})["id"]

T = {"input_key": "text"}
nodes = [
    op("html", "HtmlUrlRemoverRefiner", run=T),
    op("entity", "HtmlEntityRefiner", run=T),
    op("length", "CharNumberFilter", {"threshold": CFG["min_chars"]}, T),
    op("special", "SpecialCharacterFilter", run=T),
    op("repeat", "NgramFilter", {"min_score": CFG["ngram_min_score"], "max_score": 1.0,
                                 "ngrams": CFG["ngram_n"], "language": "auto"}, T),
    op("dedup", "MinHashDeduplicateFilter", {"threshold": CFG["minhash_threshold"], "num_perm": 128,
                                             "use_n_gram": True, "ngram": 5}, T),
    op("repair", "PromptedRefiner", {"llm_serving": CHAT, "system_prompt": CFG["repair_prompt"]}, T),
    op("unwrap", "PandasOperator", {"process_fn": [UNWRAP]}),
    op("quality", "PromptedFilter", {"llm_serving": CHAT, "system_prompt": CFG["quality_prompt"],
                                     "min_score": CFG["quality_min_score"], "max_score": 5},
       {"input_key": "text", "output_key": "quality_score"}),
]
edges = [{"source": a["id"], "target": b["id"]} for a, b in zip(nodes, nodes[1:])]
config = {"file_path": "", "input_dataset": {"id": ds_id}, "operators": nodes, "edges": edges}
task_id = f"dq5143_{SPLIT}_{TAG}_{int(time.time())}"
t0 = time.time()
result = DataFlowEngine().run(pipeline_config=config, task_id=task_id)
out = result.get("output", {})
print(f"status={result['status']} ({time.time() - t0:.0f}s)", flush=True)
if result["status"] != "completed":
    print("error:", str(out.get("error"))[:2000])

detail_by_node = {}
for d in out.get("operators_detail", {}).values():
    detail_by_node[d.get("node_id")] = d
    print(f"  {str(d.get('node_id')):>8} {d['name']:<28} {d['status']:<10} in={d.get('input_count')} "
          f"out={d.get('sample_count')} rate={d.get('conversion_rate')}")

# per-node outputs: which ids survive each node, and the final text
survivors, final = {}, {}
for n in nodes:
    d = detail_by_node.get(n["id"])
    if not d or d.get("status") != "completed":
        continue
    recs = [json.loads(line) for line in open(d["output_file"], encoding="utf-8")]
    survivors[n["id"]] = [r["id"] for r in recs]
    if n["id"] == nodes[-1]["id"]:
        final = {r["id"]: {"text": r["text"], "quality_score": r.get("quality_score")} for r in recs}
# also keep the LLM quality score of every row that reached the scorer is not possible for
# dropped rows (filter writes survivors only); the repair node output gives repaired text.
repair_text = {}
if detail_by_node.get("repair", {}).get("status") == "completed":
    for line in open(detail_by_node["repair"]["output_file"], encoding="utf-8"):
        r = json.loads(line)
        repair_text[r["id"]] = r["text"]

summary = {
    "split": SPLIT, "tag": TAG, "task_id": task_id, "status": result["status"], "n_input": len(inp),
    "config": {k: v for k, v in CFG.items()},
    "nodes": [{"node_id": n["id"], "operator": n["name"],
               **{k: detail_by_node.get(n["id"], {}).get(k) for k in ("status", "input_count", "sample_count",
                                                                       "conversion_rate")}} for n in nodes],
    "survivors": survivors,
}
(WORK / "pipeline_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "final.json").write_text(json.dumps(final, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "repair_text.json").write_text(json.dumps(repair_text, ensure_ascii=False, indent=1), encoding="utf-8")
print("kept", len(final), "of", len(inp), "->", WORK)
