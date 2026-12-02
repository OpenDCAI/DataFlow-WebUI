"""5.1.5.4 demo chain through the harness engine: video -> caption -> summary -> image.

Usage (with MM_API_BASE / MM_API_KEY exported, e.g. ``source .mm_api_env``):
    cd mm-df-harness/backend
    /data/hrm/.venv-mm/bin/python ../evaluation/video_chain_5154/run_video_chain.py <work_dir> [video ...]

Without video arguments the newest seedance video under
/data/hrm/claude-tmp/real_e2e/cache is used when present.  An ffmpeg test clip
(lavfi testsrc, 4 s) and an empty row are always added: the empty row shows
that VideoCaptionGenerator keeps it with None and GeneratedArtifactFilter drops
it at the end.  Results are written to ``results/chain_result.json`` next to
this script (no API key, only paths and texts).
"""
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))  # harness backend package `app`
BASE = os.environ["MM_API_BASE"].rstrip("/")
KEY = os.environ["MM_API_KEY"]
WORK = Path(sys.argv[1]).resolve()
WORK.mkdir(parents=True, exist_ok=True)
VIDEOS = sys.argv[2:] or sorted(glob.glob(
    "/data/hrm/claude-tmp/real_e2e/cache/video_sync_*_output/nodes/gen/dataflow_output/"
    "decompose_synthesize_video/*.mp4"))[-1:]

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

KEYP = {"name": "api_key", "value": KEY}  # injected by the harness, never written out
CHAT = servings._set("chat", "APILLMServing_request", [
    {"name": "api_url", "value": f"{BASE}/v1/chat/completions"},
    {"name": "model_name", "value": "gpt-5.4-mini"},
    {"name": "max_workers", "value": 4}, KEYP])
VLM = servings._set("vlm", "APIVLMServing_openai", [
    {"name": "api_url", "value": f"{BASE}/v1"},
    {"name": "model_name", "value": "gpt-5.4-mini"},
    {"name": "max_workers", "value": 4}, KEYP])
# SkillRouteImageGenerator reads its image-API key from the env var named by
# key_name_of_api_key (default DF_IMAGE_API_KEY); the harness does not inject it.
os.environ["DF_IMAGE_API_KEY"] = KEY

# Test clip: colour bars with a running counter (synthetic, no licence issue).
clip = WORK / "testsrc_counter.mp4"
if not clip.exists():
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=duration=4:size=480x360:rate=10", "-pix_fmt", "yuv420p", str(clip)],
                   check=True, timeout=120)
rows = [{"id": f"v{i}", "video_path": str(p)} for i, p in enumerate(VIDEOS)]
rows += [{"id": "testsrc", "video_path": str(clip)}, {"id": "empty", "video_path": ""}]
ds_path = WORK / "videos.jsonl"
ds_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
ds_id = datasets.add_or_update({"name": "videos_5154", "root": str(ds_path),
                                "pipeline": "video_chain_5154", "meta": {}})["id"]

SUMMARY_PROMPT = (
    "你是视频内容编辑。请把下面的视频描述浓缩成一段 80 字以内的中文摘要，突出主体、场景和"
    "最关键的一个画面，使其可以直接作为一张插画的生成提示词。只输出摘要正文。\n视频描述："
)


def op(node_id, name, init=None, run=None):
    as_params = lambda d: [{"name": k, "value": v} for k, v in (d or {}).items()]
    return {"id": node_id, "name": name, "params": {"init": as_params(init), "run": as_params(run)}}


operators = [
    op("caption", "VideoCaptionGenerator", {"vlm_serving": VLM, "num_frames": 8},
       {"input_video_key": "video_path", "output_key": "video_caption"}),
    op("summary", "PromptedGenerator", {"llm_serving": CHAT, "user_prompt": SUMMARY_PROMPT},
       {"input_key": "video_caption", "output_key": "video_summary"}),
    op("image", "SkillRouteImageGenerator",
       {"llm_serving": CHAT, "api_base": BASE, "model": "gpt-image-2",
        "save_dir": str(WORK / "images")},
       {"input_key": "video_summary", "output_key": "image_path"}),
    op("keep", "GeneratedArtifactFilter", run={"input_key": "image_path"}),
]
edges = [{"source": "caption", "target": "summary"}, {"source": "summary", "target": "image"},
         {"source": "image", "target": "keep"}]
config = {"file_path": "", "input_dataset": {"id": ds_id}, "operators": operators, "edges": edges}

started = time.time()
result = DataFlowEngine().run(pipeline_config=config, task_id=f"video5154_{int(started)}")
elapsed = time.time() - started
out = result.get("output", {})
print(f"\n===== video chain status={result['status']} ({elapsed:.0f}s)")
if result["status"] != "completed":
    print("error:", str(out.get("error"))[:1500].replace(KEY, "***"))

nodes, table = {}, []
for detail in out.get("operators_detail", {}).values():
    nodes[detail.get("node_id")] = detail
    table.append({k: detail.get(k) for k in
                  ("node_id", "name", "status", "input_count", "sample_count", "conversion_rate")})
    print(f"  {str(detail.get('node_id')):>8} {detail['name']:<26} {detail['status']:<10} "
          f"in={detail.get('input_count')} out={detail.get('sample_count')} "
          f"rate={detail.get('conversion_rate')}")
    if detail["status"] == "failed":
        print("    error:", str(detail.get("error"))[:800].replace(KEY, "***"))


def rows_of(node_id):
    node = nodes.get(node_id) or {}
    if node.get("status") != "completed":
        return []
    return [json.loads(line) for line in open(node["output_file"], encoding="utf-8")]


samples = []
by_id = {r["id"]: r for r in rows_of("image")}
kept = {r["id"] for r in rows_of("keep")}
for r in rows_of("summary"):
    img = by_id.get(r["id"], {})
    samples.append({
        "id": r["id"], "video_path": r.get("video_path"),
        "video_caption": r.get("video_caption"), "video_summary": r.get("video_summary"),
        "skill_id": img.get("skill_id"), "image_path": img.get("image_path"),
        "kept_by_filter": r["id"] in kept,
    })
for s in samples:
    print(json.dumps(s, ensure_ascii=False, indent=1))

(HERE / "results").mkdir(exist_ok=True)
(HERE / "results" / "chain_result.json").write_text(json.dumps({
    "status": result["status"], "elapsed_s": round(elapsed), "models": {
        "caption_vlm": "gpt-5.4-mini", "summary_llm": "gpt-5.4-mini", "image": "gpt-image-2"},
    "nodes": table, "samples": samples,
}, ensure_ascii=False, indent=2), encoding="utf-8")
