"""Image -> text through the harness DAG (metric 4b image->text, and the "ours"
system for metric 3).

DAG: PromptedVQAGenerator(APIVLMServing_openai, gpt-5.4-mini, COCO-style caption
instruction) on the sampled COCO Karpathy-test images.

Usage:  python run_caption.py [limit]
Output: $EVAL_DATA/captions_ours.jsonl  (id, image_path, caption)
"""
import json
import sys

import harness_env as H

LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else None
MODEL = "gpt-5.4-mini"
CAPTION_PROMPT = (
    "You are an image captioning system. Write exactly ONE short English sentence (about 8-14 words) "
    "that describes the main subjects, what they are doing and the setting of the image, in the plain, "
    "literal style of COCO captions, for example: 'A man riding a motorcycle down a dirt road.' or "
    "'Two plates of food on a wooden table.' Do not speculate, do not add mood or style words, "
    "and output only the caption."
)

items = [json.loads(l) for l in open(H.DATA / "coco" / "items.jsonl", encoding="utf-8")]
if LIMIT:
    items = items[:LIMIT]
WORK = H.DATA / "runs" / f"caption_ours{'_n%d' % LIMIT if LIMIT else ''}"
H.init_harness(WORK)
vlm = H.vlm_serving("captioner", MODEL, workers=6)
ds = H.dataset("coco_images", [{"id": it["id"], "image_path": it["image_path"]} for it in items])
result, nodes = H.execute("caption_ours", ds, [
    H.op("caption", "PromptedVQAGenerator", {"llm_serving": vlm, "system_prompt": CAPTION_PROMPT},
         {"input_key": "image_path", "output_key": "caption"}),
], [])
if nodes.get("caption", {}).get("status") != "completed":
    sys.exit("caption pipeline failed")
rows = H.rows_of(nodes["caption"])
out = H.DATA / f"captions_ours{'_n%d' % LIMIT if LIMIT else ''}.jsonl"
out.write_text("\n".join(json.dumps({"id": r["id"], "image_path": r["image_path"],
                                     "caption": (r["caption"] or "").strip().strip('"')},
                                    ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
H.dump("caption_ours_run.json", {"model": MODEL, "operator": "PromptedVQAGenerator",
                                 "system_prompt": CAPTION_PROMPT, "n": len(rows),
                                 "empty": sum(1 for r in rows if not (r["caption"] or "").strip()),
                                 "nodes": H.node_summary(nodes)})
for r in rows[:5]:
    print(r["id"], "|", r["caption"])
