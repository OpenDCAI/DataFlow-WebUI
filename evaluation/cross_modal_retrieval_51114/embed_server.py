"""Local jina-protocol embedding server (CLIP / SigLIP) for the 5.1.1.1.4 retrieval evaluation.

Derived from /data/hrm/claude-tmp/clip_jina_server.py; adds SigLIP support
(AutoModel), fp16 on GPU, parallel image decoding and micro-batching.

POST /v1/embeddings {"model", "input": [{"text": ...} | {"image": url_or_data_uri} | "text"]}
  -> {"data": [{"index", "embedding"}], "model"}   (L2-normalised vectors)

Round 2: a sentence-transformers style text encoder directory (BERT/MPNet with a
1_Pooling/config.json, e.g. BAAI/bge-large-en-v1.5, sentence-transformers/all-mpnet-base-v2)
is also accepted; it serves text only (CLS or mean pooling as configured, L2-normalised).
CLIP/SigLIP behaviour is unchanged.

Usage: CUDA_VISIBLE_DEVICES=4 python embed_server.py <model_dir> <port>
"""
import json
import os
import base64
import io
import re
import string
import sys
from concurrent.futures import ThreadPoolExecutor

import requests
import torch
import uvicorn
from fastapi import FastAPI, HTTPException
from PIL import Image
from transformers import AutoImageProcessor, AutoModel, AutoTokenizer, PreTrainedTokenizerFast

MODEL_DIR, PORT = sys.argv[1], int(sys.argv[2])
device = "cuda" if torch.cuda.is_available() else "cpu"
dtype = torch.float16 if device == "cuda" else torch.float32
model = AutoModel.from_pretrained(MODEL_DIR, dtype=dtype).to(device).eval()
IS_SIGLIP = "siglip" in model.config.model_type
POOLING_CFG = os.path.join(MODEL_DIR, "1_Pooling", "config.json")
IS_SENTENCE = os.path.isfile(POOLING_CFG)  # sentence-transformers text encoder
image_processor = None if IS_SENTENCE else AutoImageProcessor.from_pretrained(MODEL_DIR)
if IS_SENTENCE:
    tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR)
    POOL_CLS = json.load(open(POOLING_CFG)).get("pooling_mode_cls_token", False)
    _st_cfg = os.path.join(MODEL_DIR, "sentence_bert_config.json")
    MAX_LEN = json.load(open(_st_cfg)).get("max_seq_length", 512) if os.path.isfile(_st_cfg) else 512
elif IS_SIGLIP:
    # SiglipTokenizer needs the compiled sentencepiece package, which is not in this env.
    # The fast tokenizer from tokenizer.json plus SigLIP's text canonicalisation (lower-case,
    # strip punctuation, collapse spaces) gives identical ids; see siglip_tok_check.py.
    tokenizer = PreTrainedTokenizerFast(tokenizer_file=f"{MODEL_DIR}/tokenizer.json")
    tokenizer.pad_token = "</s>"
else:
    tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR)


def canonicalize(text: str) -> str:
    text = text.lower().translate(str.maketrans("", "", string.punctuation))
    return re.sub(r"\s+", " ", text).strip()

MICRO = 64
pool = ThreadPoolExecutor(8)
app = FastAPI()


def load_image(ref: str) -> Image.Image:
    if ref.startswith("data:"):
        data = base64.b64decode(ref.split(",", 1)[1])
    elif ref.startswith(("http://", "https://")):
        data = requests.get(ref, timeout=60).content
    else:
        data = base64.b64decode(ref)
    return Image.open(io.BytesIO(data)).convert("RGB")


def embed_texts(texts):
    out = []
    for s in range(0, len(texts), MICRO):
        chunk = texts[s:s + MICRO]
        if IS_SENTENCE:
            enc = tokenizer(chunk, return_tensors="pt", padding=True, truncation=True, max_length=MAX_LEN)
            enc = {k: v.to(device) for k, v in enc.items()}
            hidden = model(**enc).last_hidden_state.float()
            if POOL_CLS:
                pooled = hidden[:, 0]
            else:
                mask = enc["attention_mask"].unsqueeze(-1).float()
                pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
            out.append(torch.nn.functional.normalize(pooled, dim=-1))
            continue
        if IS_SIGLIP:  # SigLIP was trained with max_length padding (64 tokens)
            enc = tokenizer([canonicalize(t) for t in chunk], return_tensors="pt", padding="max_length",
                            truncation=True, max_length=64)
            enc = {"input_ids": enc["input_ids"]}
        else:
            enc = tokenizer(chunk, return_tensors="pt", padding=True, truncation=True, max_length=77)
        enc = {k: v.to(device) for k, v in enc.items()}
        out.append(torch.nn.functional.normalize(model.get_text_features(**enc).float(), dim=-1))
    return torch.cat(out)


def embed_images(images):
    out = []
    for s in range(0, len(images), MICRO):
        enc = image_processor(images=images[s:s + MICRO], return_tensors="pt")
        pix = enc["pixel_values"].to(device, dtype)
        out.append(torch.nn.functional.normalize(model.get_image_features(pixel_values=pix).float(), dim=-1))
    return torch.cat(out)


@app.post("/v1/embeddings")
def embeddings(body: dict):
    items = body.get("input")
    if not isinstance(items, list) or not items:
        raise HTTPException(400, "input must be a nonempty list")
    out = [None] * len(items)
    texts, images = [], []
    for i, item in enumerate(items):
        if isinstance(item, str):
            texts.append((i, item))
        elif isinstance(item, dict) and "text" in item:
            texts.append((i, item["text"]))
        elif isinstance(item, dict) and "image" in item:
            images.append((i, item["image"]))
        else:
            raise HTTPException(400, f"unsupported input item {i}")
    with torch.no_grad():
        if texts:
            for (i, _), v in zip(texts, embed_texts([t for _, t in texts])):
                out[i] = v.cpu().tolist()
        if images:
            if IS_SENTENCE:
                raise HTTPException(400, "this server is a text-only sentence encoder")
            pil = list(pool.map(load_image, [r for _, r in images]))
            for (i, _), v in zip(images, embed_images(pil)):
                out[i] = v.cpu().tolist()
    return {"model": body.get("model"), "data": [{"index": i, "embedding": v} for i, v in enumerate(out)]}


uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
