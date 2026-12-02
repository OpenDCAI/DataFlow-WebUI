"""Reference row (not part of the pipeline): a VLM answers with the real image attached.

Usage: python direct_vlm_reference.py <out.jsonl> [limit]   (MM_API_BASE / MM_API_KEY exported)
Resumable: rows already in <out.jsonl> are skipped.
"""
import base64
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from openai import OpenAI

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prompts import DIRECT_VLM_TEMPLATE  # noqa: E402

DATA = Path(os.environ.get("LCF_DATA", "/data/hrm/eval-data/long_chain_fusion_51114"))
MODEL = os.environ.get("LCF_VLM_MODEL", "gpt-5.4-mini")
OUT = Path(sys.argv[1])
LIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else 0
client = OpenAI(api_key=os.environ["MM_API_KEY"], base_url=os.environ["MM_API_BASE"].rstrip("/") + "/v1")

rows = [json.loads(l) for l in open(DATA / "scienceqa_img_sample.jsonl", encoding="utf-8")]
rows = rows[:LIMIT] if LIMIT else rows
done = {json.loads(l)["id"] for l in open(OUT)} if OUT.exists() else set()
todo = [r for r in rows if r["id"] not in done]


def ask(r):
    b64 = base64.b64encode(open(r["image_path"], "rb").read()).decode()
    prompt = DIRECT_VLM_TEMPLATE.format(question=r["question"], hint=r["hint"], options=r["options"])
    for attempt in range(4):
        try:
            resp = client.chat.completions.create(model=MODEL, temperature=0.0, timeout=180, messages=[
                {"role": "system", "content": "You are a careful science tutor."},
                {"role": "user", "content": [{"type": "text", "text": prompt},
                                             {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}]}])
            return {"id": r["id"], "direct_vlm_response": resp.choices[0].message.content}
        except Exception as e:  # noqa: BLE001
            err = type(e).__name__
            time.sleep(5 * (attempt + 1))
    return {"id": r["id"], "direct_vlm_response": None, "error": err}


with ThreadPoolExecutor(max_workers=4) as pool, open(OUT, "a", encoding="utf-8") as f:
    for i, res in enumerate(pool.map(ask, todo), 1):
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
        f.flush()
        if i % 50 == 0:
            print(f"{i}/{len(todo)}", flush=True)
print("done", len(todo), "->", OUT)
