"""Text -> image through the harness DAG (metric 4b text->image, and the "ours"
system for the image-generation part of metric 3).

DAG: SkillRouteImageGenerator(skill routing + prompt rewrite by gpt-5.4-mini,
     image by gpt-image-2) -> GeneratedArtifactFilter -> ImageMatchEvaluator
     (yes/no prompt match by gpt-5.4-mini; an operator-level sanity signal,
     the 1-5 relevance score is produced separately by judge.py).

Usage:  python run_t2i.py [limit]
Output: $EVAL_DATA/t2i_ours.jsonl  (id, prompt, category, image_path, enhanced_prompt, skill_id, ImageMatchScore)
"""
import json
import sys

import harness_env as H

LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else None
items = [json.loads(l) for l in open(H.DATA / "parti" / "prompts.jsonl", encoding="utf-8")]
if LIMIT:
    items = items[:LIMIT]
suffix = f"_n{LIMIT}" if LIMIT else ""
WORK = H.DATA / "runs" / f"t2i_ours{suffix}"
H.init_harness(WORK)
chat = H.chat_serving("router", "gpt-5.4-mini")
vlm = H.vlm_serving("matcher", "gpt-5.4-mini")
ds = H.dataset("parti_prompts", items)
result, nodes = H.execute("t2i_ours", ds, [
    H.op("gen", "SkillRouteImageGenerator",
         {"llm_serving": chat, "api_base": H.BASE, "model": "gpt-image-2", "size": "1024x1024",
          "save_dir": str(WORK / "images")},
         {"input_key": "prompt", "output_key": "image_path"}),
    H.op("keep", "GeneratedArtifactFilter", run={"input_key": "image_path"}),
    H.op("match", "ImageMatchEvaluator", {"vlm_serving": vlm},
         {"input_image_key": "image_path", "input_prompt_key": "prompt"}),
], [{"source": "gen", "target": "keep"}, {"source": "keep", "target": "match"}])
if nodes.get("match", {}).get("status") != "completed":
    sys.exit("t2i pipeline failed")
rows = H.rows_of(nodes["match"])
keys = ("id", "prompt", "category", "challenge", "image_path", "enhanced_prompt", "skill_id", "ImageMatchScore")
(H.DATA / f"t2i_ours{suffix}.jsonl").write_text(
    "\n".join(json.dumps({k: r.get(k) for k in keys}, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
H.dump(f"t2i_ours_run{suffix}.json", {
    "image_model": "gpt-image-2", "router_rewriter": "gpt-5.4-mini", "n_prompts": len(items),
    "n_images": len(rows), "image_match_rate": sum(r["ImageMatchScore"] for r in rows) / max(len(rows), 1),
    "skills": {s: sum(1 for r in rows if r.get("skill_id") == s) for s in {r.get("skill_id") for r in rows}},
    "nodes": H.node_summary(nodes)})
