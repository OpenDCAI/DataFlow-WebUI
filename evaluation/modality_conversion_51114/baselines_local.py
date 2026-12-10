"""Open-source baselines run locally (no API):

  blip     Salesforce/blip-image-captioning-base (BLIP, ICML 2022; COCO-finetuned)
           captions the same COCO images; beam=3, max_length=20, min_length=5
           (BLIP's COCO captioning setting,
           prompt "a picture of").
  sdturbo  stabilityai/sd-turbo (Stable Diffusion 2.1 distilled) generates
           images for the same PartiPrompts; 512x512, 1 step, guidance 0
           (the model card setting).

Usage:  CUDA_VISIBLE_DEVICES=<free gpu> python baselines_local.py blip|sdturbo
        python baselines_local.py blip <items.jsonl> <out.jsonl>   (round 2: BLIP on the dev split)
"""
import json
import os
import sys
from pathlib import Path

import torch

DATA = Path(os.environ.get("EVAL_DATA", "/data/hrm/eval-data/modality_conversion_51114"))
MODELS = DATA / "models"
dev = "cuda" if torch.cuda.is_available() else "cpu"
dtype = torch.float16 if dev == "cuda" else torch.float32
which = sys.argv[1]

if which == "blip":
    from PIL import Image
    from transformers import BlipForConditionalGeneration, BlipProcessor

    path = MODELS / "blip-image-captioning-base"
    proc = BlipProcessor.from_pretrained(path)
    # The checkpoint is only published as pytorch_model.bin; transformers 4.57 refuses
    # torch.load on torch<2.6, so load the state dict ourselves (weights_only=True).
    from transformers import BlipConfig
    model = BlipForConditionalGeneration(BlipConfig.from_pretrained(path))
    missing, unexpected = model.load_state_dict(
        torch.load(path / "pytorch_model.bin", map_location="cpu", weights_only=True), strict=False)
    print("missing:", missing, "unexpected:", unexpected)
    model = model.to(dev, dtype).eval()
    # optional args (round 2 dev split): items.jsonl and output path
    items_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DATA / "coco" / "items.jsonl"
    out_path = Path(sys.argv[3]) if len(sys.argv) > 3 else DATA / "captions_blip.jsonl"
    items = [json.loads(l) for l in open(items_path, encoding="utf-8")]
    out = []
    for i in range(0, len(items), 8):
        batch = items[i:i + 8]
        images = [Image.open(it["image_path"]).convert("RGB") for it in batch]
        # BLIP was finetuned on COCO with the text prompt "a picture of " (BLIP repo,
        # configs/caption_coco.yaml); generation is conditioned on it and it is stripped.
        inputs = proc(images=images, text=["a picture of"] * len(images), return_tensors="pt").to(dev)
        inputs["pixel_values"] = inputs["pixel_values"].to(dtype)
        with torch.no_grad():
            ids = model.generate(**inputs, num_beams=3, max_length=20, min_length=5)
        for it, text in zip(batch, proc.batch_decode(ids, skip_special_tokens=True)):
            text = text.strip()
            text = text[len("a picture of"):].strip() if text.startswith("a picture of") else text
            out.append({"id": it["id"], "image_path": it["image_path"], "caption": text})
        print(i, out[-1]["caption"], flush=True)
    out_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in out) + "\n", encoding="utf-8")

elif which == "sdturbo":
    from diffusers import AutoPipelineForText2Image

    pipe = AutoPipelineForText2Image.from_pretrained(MODELS / "sd-turbo", torch_dtype=dtype,
                                                     variant="fp16" if dev == "cuda" else None).to(dev)
    pipe.set_progress_bar_config(disable=True)
    items = [json.loads(l) for l in open(DATA / "parti" / "prompts.jsonl", encoding="utf-8")]
    img_dir = DATA / "sdturbo_images"
    img_dir.mkdir(exist_ok=True)
    out = []
    for it in items:
        path = img_dir / f"{it['id']}.png"
        if not path.exists():
            g = torch.Generator(device=dev).manual_seed(0)
            image = pipe(prompt=it["prompt"], num_inference_steps=1, guidance_scale=0.0,
                         height=512, width=512, generator=g).images[0]
            image.save(path)
        out.append({**it, "image_path": str(path)})
        print(it["id"], flush=True)
    (DATA / "t2i_sdturbo.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in out) + "\n", encoding="utf-8")
else:
    sys.exit("usage: baselines_local.py blip|sdturbo")
