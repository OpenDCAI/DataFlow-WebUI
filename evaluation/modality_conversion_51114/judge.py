"""LLM-as-judge relevance scoring (1-5) and pairwise caption preference.

Judge model: gpt-5.6-sol (default; JUDGE_MODEL env) through the OpenAI-compatible
gateway -- a different model from every generator under test (captions:
gpt-5.4-mini / BLIP; images: gpt-image-2 / SD-Turbo).  temperature 0.
Images are downscaled to <=768px JPEG before sending (same treatment for all systems).

Usage:
  python judge.py t2i   <jsonl with prompt,image_path>  <tag>
  python judge.py i2t   <jsonl with caption,image_path> <tag>
  python judge.py mismatch_t2i <t2i jsonl> <tag>     # prompt i paired with image of another category
  python judge.py mismatch_i2t <caption jsonl> <tag> # caption i paired with image i+50
  python judge.py pref  <captions A jsonl> <captions B jsonl> <tag>   # which caption is better
Results are cached per item in $EVAL_DATA/judge/<tag>.jsonl (re-running resumes).
"""
import base64
import io
import json
import os
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from openai import OpenAI
from PIL import Image

DATA = Path(os.environ.get("EVAL_DATA", "/data/hrm/eval-data/modality_conversion_51114"))
JUDGE = os.environ.get("JUDGE_MODEL", "gpt-5.6-sol")
client = OpenAI(base_url=os.environ["MM_API_BASE"].rstrip("/") + "/v1", api_key=os.environ["MM_API_KEY"])

RUBRIC = """Score 1-5:
5 = fully consistent: every main object, attribute (colour, count, size), action, spatial relation and any written text mentioned is correct; nothing contradicts.
4 = mostly consistent: main content correct; one minor detail missing or slightly off.
3 = partially consistent: the main subject is right but several details are missing or wrong.
2 = weakly related: only a few elements match; the main subject, scene or key relation is wrong.
1 = unrelated or clearly contradictory."""

T2I_PROMPT = """You are a strict evaluator of text-to-image generation. Judge how well the IMAGE matches the TEXT PROMPT (semantic relevance / faithfulness only; ignore aesthetics and resolution). For abstract or stylistic prompts, judge whether the requested concept/style is recognisably depicted.
{rubric}

TEXT PROMPT: {text}

Reply with JSON only: {{"score": <1-5 integer>, "reason": "<one short sentence>"}}"""

I2T_PROMPT = """You are a strict evaluator of image captions. Judge how well the CAPTION describes the IMAGE (relevance and correctness). A short caption need not list every detail: judge whether what it states is correct and whether it captures the main content; penalise hallucinated or wrong content.
{rubric}

CAPTION: {text}

Reply with JSON only: {{"score": <1-5 integer>, "reason": "<one short sentence>"}}"""

PREF_PROMPT = """You are evaluating two captions for the same IMAGE. Which caption describes the image better (more accurate, captures the main content, no hallucinations)? Length alone is not a merit.

Caption A: {a}
Caption B: {b}

Reply with JSON only: {{"winner": "A" | "B" | "tie", "reason": "<one short sentence>"}}"""


def image_url(path):
    im = Image.open(path).convert("RGB")
    im.thumbnail((768, 768))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def ask(path, text):
    for attempt in range(6):
        try:
            r = client.chat.completions.create(model=JUDGE, temperature=0, messages=[{"role": "user", "content": [
                {"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": image_url(path)}}]}],
                timeout=180)
            content = r.choices[0].message.content or ""
            m = re.search(r"\{.*\}", content, re.S)
            return json.loads(m.group()), content
        except Exception as exc:  # 503 / malformed reply: retry
            err = exc
            time.sleep(3 * (attempt + 1))
    return None, f"ERROR {type(err).__name__}: {str(err)[:200]}"


def load(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def run(tasks, tag):
    """tasks: list of dict(key, image_path, prompt_text, **meta)."""
    out_path = DATA / "judge" / f"{tag}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    done = {r["key"]: r for r in load(out_path)} if out_path.exists() else {}
    todo = [t for t in tasks if t["key"] not in done or done[t["key"]].get("parsed") is None]

    def work(t):
        parsed, raw = ask(t["image_path"], t.pop("prompt_text"))
        return {**t, "judge": JUDGE, "parsed": parsed, "raw": raw}

    with ThreadPoolExecutor(int(os.environ.get("JUDGE_WORKERS", "6"))) as ex:
        for res in ex.map(work, todo):
            done[res["key"]] = res
            print(res["key"], res["parsed"], flush=True)
    rows = [done[t["key"]] for t in tasks]
    out_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"{tag}: {len(rows)} judged, {sum(r['parsed'] is None for r in rows)} failed")


mode = sys.argv[1]
if mode in ("t2i", "i2t"):
    rows, tag = load(sys.argv[2]), sys.argv[3]
    tmpl, field = (T2I_PROMPT, "prompt") if mode == "t2i" else (I2T_PROMPT, "caption")
    run([{"key": r["id"], "image_path": r["image_path"], "text": r[field],
          "prompt_text": tmpl.format(rubric=RUBRIC, text=r[field])} for r in rows if r.get("image_path")], tag)
elif mode == "mismatch_t2i":
    rows, tag = [r for r in load(sys.argv[2]) if r.get("image_path")], sys.argv[3]
    rng = random.Random(0)
    tasks = []
    for r in rng.sample(rows, 15):
        other = rng.choice([o for o in rows if o["category"] != r["category"]])
        tasks.append({"key": f"{r['id']}~{other['id']}", "image_path": r["image_path"], "text": other["prompt"],
                      "prompt_text": T2I_PROMPT.format(rubric=RUBRIC, text=other["prompt"])})
    run(tasks, tag)
elif mode == "mismatch_i2t":
    rows, tag = load(sys.argv[2]), sys.argv[3]
    n = len(rows)
    tasks = [{"key": f"{rows[i]['id']}~{rows[(i + n // 2) % n]['id']}", "image_path": rows[i]["image_path"],
              "text": rows[(i + n // 2) % n]["caption"],
              "prompt_text": I2T_PROMPT.format(rubric=RUBRIC, text=rows[(i + n // 2) % n]["caption"])}
             for i in range(0, n, max(1, n // 20))][:20]
    run(tasks, tag)
elif mode == "pref":
    a_rows = {r["id"]: r for r in load(sys.argv[2])}
    b_rows = {r["id"]: r for r in load(sys.argv[3])}
    tag = sys.argv[4]
    rng = random.Random(0)
    tasks = []
    for key in sorted(a_rows.keys() & b_rows.keys()):
        swap = rng.random() < 0.5  # randomise position to cancel position bias
        first, second = (b_rows[key], a_rows[key]) if swap else (a_rows[key], b_rows[key])
        tasks.append({"key": key, "image_path": a_rows[key]["image_path"], "swap": swap,
                      "caption_sys1": a_rows[key]["caption"], "caption_sys2": b_rows[key]["caption"],
                      "prompt_text": PREF_PROMPT.format(a=first["caption"], b=second["caption"])})
    run(tasks, tag)
else:
    sys.exit(__doc__)
