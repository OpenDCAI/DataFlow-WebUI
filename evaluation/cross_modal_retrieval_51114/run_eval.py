"""5.1.1.1.4 cross-modal retrieval evaluation through the DataFlow-Harness DAG engine.

Every embedding and every Recall@K number is produced by DataFlow operators
(MultimodalEmbeddingGenerator, CrossModalRetrievalEvaluator) served by
APIMultimodalEmbeddingServing (protocol 'jina') pointing at a local embedding
server (embed_server.py), executed by DataFlowEngine().run as a DAG.

Usage (cwd = mm-df-harness/backend):
    python ../evaluation/cross_modal_retrieval_51114/run_eval.py <task> <model_label>
tasks:
    flickr30k       Flickr30K 1K test (Karpathy), 1000 images x 5 captions; t2i + i2t
    msrvtt          MSR-VTT 1K-A (JSFusion) 1000 videos x 1 caption; t2v + v2t
    msrvtt_multicap MSR-VTT 1K-A videos x all 20 reference captions (reuses video
                    embeddings from the 'msrvtt' run); t2v + v2t, grouped by video
    msvd            MSVD test 670 videos x all captions (~27.7K); t2v + v2t, grouped by video
env: EMBED_URL (default http://127.0.0.1:18951/v1/embeddings), DATA_ROOT, WORK_ROOT, NUM_FRAMES (12)
"""
import json
import os
import sys
import time
from pathlib import Path

TASK, LABEL = sys.argv[1], sys.argv[2]
HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_ROOT", "/data/hrm/eval-data/cross_modal_retrieval_51114"))
WORK = Path(os.environ.get("WORK_ROOT", DATA / "work")) / f"{TASK}_{LABEL}"
RESULTS = HERE / "results"
EMBED_URL = os.environ.get("EMBED_URL", "http://127.0.0.1:18951/v1/embeddings")
NUM_FRAMES = int(os.environ.get("NUM_FRAMES", "12"))
WORK.mkdir(parents=True, exist_ok=True)
RESULTS.mkdir(exist_ok=True)
sys.path.insert(0, str(HERE.parent.parent / "backend"))  # harness backend (app.*)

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

# Local server is unauthenticated -> no api key parameter.
EMB = servings._set("embed", "APIMultimodalEmbeddingServing", [
    {"name": "api_url", "value": EMBED_URL},
    {"name": "model_name", "value": LABEL},
    {"name": "protocol", "value": "jina"},
    {"name": "read_timeout", "value": 600.0}])


def dataset(name, rows):
    path = WORK / f"{name}.jsonl"
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return datasets.add_or_update({"name": name, "root": str(path), "pipeline": "eval_51114", "meta": {}})["id"]


def op(node_id, name, init=None, run=None):
    as_params = lambda d: [{"name": k, "value": v} for k, v in (d or {}).items()]
    return {"id": node_id, "name": name, "params": {"init": as_params(init), "run": as_params(run)}}


def chain(*ops):
    return list(ops), [{"source": a["id"], "target": b["id"]} for a, b in zip(ops, ops[1:])]


def execute(label, ds_id, operators, edges):
    config = {"file_path": "", "input_dataset": {"id": ds_id}, "operators": operators, "edges": edges}
    task_id = f"{label}_{int(time.time())}"
    started = time.time()
    result = DataFlowEngine().run(pipeline_config=config, task_id=task_id)
    out = result.get("output", {})
    print(f"\n===== {label} status={result['status']} ({time.time() - started:.0f}s)", flush=True)
    nodes = {}
    for detail in out.get("operators_detail", {}).values():
        nodes[detail.get("node_id")] = detail
        print(f"  {str(detail.get('node_id')):>10} {detail['name']:<34} {detail['status']:<10} "
              f"in={detail.get('input_count')} out={detail.get('sample_count')}", flush=True)
        if detail["status"] == "failed":
            print("    error:", str(detail.get("error"))[:2000])
    if result["status"] != "completed":
        raise SystemExit(f"pipeline failed: {str(out.get('error'))[:2000]}")
    return task_id, nodes, time.time() - started


def evaluators(q, c, group, prefix, summ):
    """Both directions: q->c and c->q."""
    return [
        op(f"{prefix}_fwd", "CrossModalRetrievalEvaluator", {"top_k": [1, 5, 10]},
           {"input_query_embedding_key": q, "input_candidate_embedding_key": c, "input_group_key": group,
            "output_rank_key": "rank_fwd", "output_summary_path": str(summ["fwd"])}),
        op(f"{prefix}_bwd", "CrossModalRetrievalEvaluator", {"top_k": [1, 5, 10]},
           {"input_query_embedding_key": c, "input_candidate_embedding_key": q, "input_group_key": group,
            "output_rank_key": "rank_bwd", "output_summary_path": str(summ["bwd"])}),
    ]


def finish(names, summ, nodes, seconds, extra):
    res = {"task": TASK, "model": LABEL, "embed_protocol": "jina (APIMultimodalEmbeddingServing)",
           "elapsed_seconds": round(seconds, 1), **extra}
    for key, direction in names.items():
        res[direction] = json.loads(Path(summ[key]).read_text())
    res["nodes"] = {k: {"name": v["name"], "status": v["status"], "input_count": v.get("input_count"),
                        "sample_count": v.get("sample_count"), "output_file": v.get("output_file")}
                    for k, v in nodes.items()}
    out = RESULTS / f"{TASK}_{LABEL}.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2))
    print(json.dumps({d: res[d] for d in names.values()}, indent=1))
    print("saved", out)


summ = {"fwd": WORK / "summary_fwd.json", "bwd": WORK / "summary_bwd.json"}

if TASK == "flickr30k":
    import ast
    import csv
    img_dir = DATA / "flickr30k" / "images" / "images_flickr_1k_test"
    rows = []
    with open(DATA / "flickr30k" / "test_1k_flickr.csv", encoding="utf-8") as f:
        for rec in csv.DictReader(f):
            caps = ast.literal_eval(rec["raw"])
            assert len(caps) == 5
            for k, cap in enumerate(caps):
                # ids without a file extension: the harness rewrites filename-like values
                # in the input dataset into absolute media paths
                stem = rec["filename"].rsplit(".", 1)[0]
                rows.append({"id": f"flickr_{stem}_{k}", "image_id": f"flickr_{stem}",
                             "image": str(img_dir / rec["filename"]), "caption": cap})
    assert len(rows) == 5000 and len({r["image_id"] for r in rows}) == 1000
    ds = dataset("flickr30k_1k_test", rows)
    ops, edges = chain(
        op("img_emb", "MultimodalEmbeddingGenerator", {"embedding_serving": EMB, "modality": "image", "batch_size": 32},
           {"input_key": "image", "output_key": "image_embedding"}),
        op("txt_emb", "MultimodalEmbeddingGenerator", {"embedding_serving": EMB, "modality": "text", "batch_size": 256},
           {"input_key": "caption", "output_key": "text_embedding"}),
        *evaluators("text_embedding", "image_embedding", "image_id", "eval", summ))
    task_id, nodes, secs = execute(f"flickr30k_{LABEL}", ds, ops, edges)
    finish({"fwd": "text_to_image", "bwd": "image_to_text"}, summ, nodes, secs,
           {"dataset": "Flickr30K 1K test (Karpathy split)", "num_images": 1000, "num_captions": 5000})

elif TASK == "msrvtt":
    vid_dir = DATA / "msrvtt" / "video"
    meta = json.loads((DATA / "msrvtt" / "msrvtt_test_1k.json").read_text())
    rows = [{"id": m["video_id"], "video_id": m["video_id"], "video": str(vid_dir / m["video"]),
             "caption": m["caption"]} for m in meta]
    assert len(rows) == 1000
    ds = dataset("msrvtt_1ka_test", rows)
    ops, edges = chain(
        op("vid_emb", "MultimodalEmbeddingGenerator",
           {"embedding_serving": EMB, "modality": "video", "batch_size": 48, "num_video_frames": NUM_FRAMES},
           {"input_key": "video", "output_key": "video_embedding"}),
        op("txt_emb", "MultimodalEmbeddingGenerator", {"embedding_serving": EMB, "modality": "text", "batch_size": 256},
           {"input_key": "caption", "output_key": "text_embedding"}),
        *evaluators("text_embedding", "video_embedding", None, "eval", summ))
    task_id, nodes, secs = execute(f"msrvtt_{LABEL}", ds, ops, edges)
    finish({"fwd": "text_to_video", "bwd": "video_to_text"}, summ, nodes, secs,
           {"dataset": "MSR-VTT 1K-A test (JSFusion split)", "num_videos": 1000, "num_captions": 1000,
            "num_video_frames": NUM_FRAMES, "frame_pooling": "mean of L2-normalised frame embeddings"})

elif TASK in ("msrvtt_multicap", "msvd"):
    # Video side: embed once with the operator (video modality, frame sampling + mean pooling),
    # then expand to one row per reference caption (the video vector is copied, not recomputed).
    if TASK == "msrvtt_multicap":
        src = json.loads((RESULTS / f"msrvtt_{LABEL}.json").read_text())["nodes"]["vid_emb"]["output_file"]
        vid_vec = {r["video_id"]: r["video_embedding"] for r in map(json.loads, open(src, encoding="utf-8"))}
        allcaps = json.loads((DATA / "msrvtt" / "MSRVTT_data.json").read_text())["sentences"]
        caps = {}
        for s in allcaps:
            if s["video_id"] in vid_vec:
                caps.setdefault(s["video_id"], []).append(s["caption"])
        vid_secs, vid_nodes = 0.0, {}
        name = "MSR-VTT 1K-A test videos x all 20 reference captions (MSRVTT_data.json)"
    else:
        vid_dir = DATA / "msvd" / "YouTubeClips"
        meta = json.loads((DATA / "msvd" / "msvd_test.json").read_text())
        caps = {}
        for m in meta:
            caps.setdefault(m["video_id"], {"video": m["video"], "caps": []})["caps"].extend(
                m["caption"] if isinstance(m["caption"], list) else [m["caption"]])
        vrows = [{"id": v, "video_id": v, "video": str(vid_dir / c["video"])} for v, c in caps.items()]
        vds = dataset("msvd_test_videos", vrows)
        ops, edges = chain(op("vid_emb", "MultimodalEmbeddingGenerator",
                              {"embedding_serving": EMB, "modality": "video", "batch_size": 48,
                               "num_video_frames": NUM_FRAMES},
                              {"input_key": "video", "output_key": "video_embedding"}))
        _, vid_nodes, vid_secs = execute(f"msvd_videos_{LABEL}", vds, ops, edges)
        vid_vec = {r["video_id"]: r["video_embedding"]
                   for r in map(json.loads, open(vid_nodes["vid_emb"]["output_file"], encoding="utf-8"))}
        caps = {v: c["caps"] for v, c in caps.items()}
        name = "MSVD test (670 videos, all reference captions)"
    rows = [{"id": f"{v}#{k}", "video_id": v, "caption": c, "video_embedding": vid_vec[v]}
            for v, cs in caps.items() for k, c in enumerate(cs)]
    ds = dataset(f"{TASK}_pairs", rows)
    ops, edges = chain(
        op("txt_emb", "MultimodalEmbeddingGenerator", {"embedding_serving": EMB, "modality": "text", "batch_size": 256},
           {"input_key": "caption", "output_key": "text_embedding"}),
        *evaluators("text_embedding", "video_embedding", "video_id", "eval", summ))
    task_id, nodes, secs = execute(f"{TASK}_{LABEL}", ds, ops, edges)
    nodes.update(vid_nodes)
    finish({"fwd": "text_to_video", "bwd": "video_to_text"}, summ, nodes, secs + vid_secs,
           {"dataset": name, "num_videos": len(caps), "num_captions": len(rows),
            "num_video_frames": NUM_FRAMES, "frame_pooling": "mean of L2-normalised frame embeddings"})
else:
    raise SystemExit(f"unknown task {TASK}")
