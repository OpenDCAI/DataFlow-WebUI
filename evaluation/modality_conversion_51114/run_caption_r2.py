"""Round 2, metric (3) captioning: COCO-style captioning through the harness DAG.

Method change vs round 1 (no fine-tuning, no test data used for choices):
  * the caption instruction follows the original COCO Captions annotation guidelines
    (Chen et al. 2015, "Microsoft COCO Captions") and shows 12 example captions sampled
    from the Karpathy *train* split ($EVAL_DATA/coco_style_examples.json, prepare_round2.py);
  * variant ``rewrite`` adds a second node: PromptedGenerator rewrites the round-1 style
    caption into one COCO-style sentence (same style examples).
The variant and model are chosen on the dev split (100 Karpathy *val* images); the frozen
choice is then run once on the 100 Karpathy test images used in round 1.

Usage:  python run_caption_r2.py <variant> dev|test [limit]
        variants: fewshot (gpt-5.4-mini), fewshot_sol (gpt-5.6-sol), rewrite (gpt-5.4-mini x2),
                  multi5 / multi5_sol (5 candidates in one call + consensus selection, consensus.py)
Output: $EVAL_DATA/r2/captions_<variant>_<split>.jsonl  (id, image_path, caption)
"""
import json
import sys

import harness_env as H

VARIANT, SPLIT = sys.argv[1], sys.argv[2]
LIMIT = int(sys.argv[3]) if len(sys.argv) > 3 else None
EXAMPLES = json.loads((H.DATA / "coco_style_examples.json").read_text(encoding="utf-8"))
EX_BLOCK = "\n".join(f"- {e}" for e in EXAMPLES)

# Original COCO annotation instructions (Chen et al. 2015, Fig. 1) + plain-wording guidance.
COCO_RULES = (
    "Follow the original COCO caption annotation instructions:\n"
    "- Describe all the important parts of the scene.\n"
    "- Do not start the sentence with \"There is\".\n"
    "- Do not describe unimportant details.\n"
    "- Do not describe things that might have happened in the future or past.\n"
    "- Do not describe what a person might say.\n"
    "- Do not give people proper names.\n"
    "- The sentence should contain at least 8 words.\n"
    "Write like an ordinary person, not an expert: use simple, common words (\"a man\", \"a woman\", "
    "\"a group of people\", \"a plate of food\", \"a city street\") instead of precise or technical terms, "
    "and only mention colors, text or small objects when they are central to the scene. "
    "Write ONE plain sentence of about 9-11 words.\n"
    f"Examples of captions written by COCO annotators for other images:\n{EX_BLOCK}\n"
)
FEWSHOT_PROMPT = ("You are a crowd worker writing a caption for the image, as in the COCO Captions dataset. "
                  + COCO_RULES + "Output only the caption for this image.")
MULTI5_PROMPT = ("You are five different crowd workers writing captions for the image, as in the COCO Captions "
                 "dataset, where every image gets 5 captions from 5 different people. "
                 + COCO_RULES.replace("Write ONE plain sentence", "Each caption must be ONE plain sentence")
                 + "Write 5 different captions for this image, one per line, with no numbering and nothing else. "
                 "Each line must be a complete caption on its own.")
REWRITE_PROMPT = ("You rewrite an image caption into the style of the COCO Captions dataset, keeping only "
                  "what the original caption says (do not add new facts). " + COCO_RULES
                  + "Output only the rewritten caption.")
# Round-1 instruction (copied from run_caption.py), first node of the ``rewrite`` variant.
R1_PROMPT = (
    "You are an image captioning system. Write exactly ONE short English sentence (about 8-14 words) "
    "that describes the main subjects, what they are doing and the setting of the image, in the plain, "
    "literal style of COCO captions, for example: 'A man riding a motorcycle down a dirt road.' or "
    "'Two plates of food on a wooden table.' Do not speculate, do not add mood or style words, "
    "and output only the caption."
)

VARIANTS = {
    "fewshot": {"model": "gpt-5.4-mini"},
    "fewshot_sol": {"model": "gpt-5.6-sol"},
    "rewrite": {"model": "gpt-5.4-mini"},
    # 5 candidates in ONE call, then consensus (MBR) selection, see consensus.py
    "multi5": {"model": "gpt-5.4-mini", "prompt": "multi5"},
    "multi5_sol": {"model": "gpt-5.6-sol", "prompt": "multi5"},
}
cfg = VARIANTS[VARIANT]
IS_MULTI = cfg.get("prompt") == "multi5"
CAPTION_SYS = MULTI5_PROMPT if IS_MULTI else FEWSHOT_PROMPT
items_path = H.DATA / ("coco_dev" if SPLIT == "dev" else "coco") / "items.jsonl"
items = [json.loads(l) for l in open(items_path, encoding="utf-8")]
if LIMIT:
    items = items[:LIMIT]
tag = f"{VARIANT}_{SPLIT}{'_n%d' % LIMIT if LIMIT else ''}"
WORK = H.DATA / "runs" / f"caption_r2_{tag}"
H.init_harness(WORK)
vlm = H.vlm_serving("captioner", cfg["model"], workers=8)
ds = H.dataset(f"coco_{SPLIT}_images", [{"id": it["id"], "image_path": it["image_path"]} for it in items])
if VARIANT == "rewrite":
    chat = H.chat_serving("rewriter", cfg["model"], workers=8)
    ops = [H.op("caption", "PromptedVQAGenerator", {"llm_serving": vlm, "system_prompt": R1_PROMPT},
                {"input_key": "image_path", "output_key": "caption_raw"}),
           H.op("rewrite", "PromptedGenerator",
                {"llm_serving": chat, "system_prompt": REWRITE_PROMPT, "user_prompt": "Caption to rewrite: "},
                {"input_key": "caption_raw", "output_key": "caption"})]
    edges, last = [{"source": "caption", "target": "rewrite"}], "rewrite"
else:
    ops = [H.op("caption", "PromptedVQAGenerator", {"llm_serving": vlm, "system_prompt": CAPTION_SYS},
                {"input_key": "image_path", "output_key": "caption_candidates" if IS_MULTI else "caption"})]
    edges, last = [], "caption"
result, nodes = H.execute(f"caption_r2_{tag}", ds, ops, edges)
if nodes.get(last, {}).get("status") != "completed":
    sys.exit("caption pipeline failed")
rows = H.rows_of(nodes[last])
clean = lambda s: (s or "").strip().strip('"').strip()
if IS_MULTI:  # consensus selection among the candidates of each image (no references involved)
    import consensus
    for r in rows:
        r["candidates"] = consensus.parse_candidates(r.get("caption_candidates"))
        r["caption"], r["consensus_scores"] = consensus.select(r["candidates"])
out_dir = H.DATA / "r2"
out_dir.mkdir(exist_ok=True)
(out_dir / f"captions_{tag}.jsonl").write_text(
    "\n".join(json.dumps({"id": r["id"], "image_path": r["image_path"], "caption": clean(r["caption"]),
                          **({"caption_raw": clean(r.get("caption_raw"))} if "caption_raw" in r else {}),
                          **({"candidates": r["candidates"], "consensus_scores": r["consensus_scores"]}
                             if IS_MULTI else {})},
                         ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
H.dump(f"caption_r2_run_{tag}.json", {
    "variant": VARIANT, "split": SPLIT, "model": cfg["model"], "n": len(rows),
    "prompts": {"caption": R1_PROMPT if VARIANT == "rewrite" else CAPTION_SYS,
                **({"rewrite": REWRITE_PROMPT} if VARIANT == "rewrite" else {})},
    "empty": sum(1 for r in rows if not clean(r["caption"])),
    **({"candidates_per_image": {str(k): v for k, v in sorted(
        __import__("collections").Counter(len(r["candidates"]) for r in rows).items())}} if IS_MULTI else {}),
    "nodes": H.node_summary(nodes)})
if IS_MULTI:  # ablation for the dev table: the first candidate only (= no consensus selection)
    (out_dir / f"captions_{VARIANT}first_{SPLIT}{'_n%d' % LIMIT if LIMIT else ''}.jsonl").write_text(
        "\n".join(json.dumps({"id": r["id"], "image_path": r["image_path"],
                              "caption": (r["candidates"] or [""])[0]}, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8")
for r in rows[:5]:
    print(r["id"], "|", clean(r["caption"]))
