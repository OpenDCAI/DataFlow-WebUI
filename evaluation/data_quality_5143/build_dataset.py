"""Build the labelled HQ/LQ evaluation set for requirement 5.1.4.3 metric 2.

Source: Alpaca-GPT4 (English + Chinese) from the GPT-4-LLM project
  https://github.com/Instruction-Tuning-with-GPT-4/GPT-4-LLM  (data license: CC BY-NC 4.0),
  fetched from its ModelScope mirrors AI-ModelScope/alpaca-gpt4-data-{en,zh} (train.csv).

Steps (all labels are fixed here, BEFORE any pipeline run):
  1. download the two JSON files (if absent) into DATA_DIR;
  2. rule pre-screen a candidate pool (length, no URL/HTML/odd chars);
  3. draw disjoint HQ candidates and LQ source samples (seed 5143);
  4. label audit: an independent strong model (gpt-5.6-sol, not used in the pipeline)
     rates each candidate 1-5; only candidates rated >= 4 are used, both as HQ rows and
     as the clean sources that LQ rows are corrupted from (cached in label_audit.json);
  5. build LQ samples by applying one documented corruption per sample;
  6. stratified 30/70 dev/test split; write labelled.jsonl + labels.json.

Usage:  python build_dataset.py
  Re-uses the shipped audit scores (results/label_audit_scores.json), so the published
  labelled set is rebuilt exactly without API calls; DQ_REAUDIT=1 re-runs the audit
  (needs MM_API_BASE / MM_API_KEY; LLM output may differ slightly).
"""
import json
import os
import random
import re
import sys
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DQ_DATA_DIR", "/data/hrm/eval-data/data_quality_5143"))
SEED = 5143
N_HQ_PER_LANG = 150
N_LQ_PER_TYPE_PER_LANG = 14
AUDIT_MODEL = "gpt-5.6-sol"
URLS = {lang: f"https://www.modelscope.cn/api/v1/datasets/AI-ModelScope/alpaca-gpt4-data-{lang}/repo"
               f"?Revision=master&FilePath=train.csv" for lang in ("en", "zh")}
CORRUPTIONS = ["html_boilerplate", "ads_url", "pii", "mojibake", "repetition", "truncation",
               "empty_or_trivial", "irrelevant_answer", "symbol_noise", "near_duplicate", "mixed_noise"]


# --------------------------------------------------------------------------- utils
def fmt(lang, ins, inp, out):
    if lang == "zh":
        head = f"指令：{ins}\n" + (f"输入：{inp}\n" if inp else "")
        return head + f"回答：{out}"
    head = f"Instruction: {ins}\n" + (f"Input: {inp}\n" if inp else "")
    return head + f"Response: {out}"


def load(lang):
    import pandas as pd
    path = DATA_DIR / "ms" / f"train_{lang}.csv"
    if not path.exists():
        print("downloading", URLS[lang], flush=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(URLS[lang], timeout=1800)
        r.raise_for_status()
        path.write_bytes(r.content)
    df = pd.read_csv(path, keep_default_na=False)
    return [{"instruction": str(a), "input": str(b), "output": str(c)}
            for a, b, c in zip(df["instruction"], df["input"], df["output"])]


BAD_PAT = re.compile(r"https?://|www\.|<[a-zA-Z/][^>]*>|&[a-z]+;|�|@\w+\.\w+|\d{11}")


def screen(lang, s):
    ins, inp, out = s["instruction"].strip(), s["input"].strip(), s["output"].strip()
    if not ins or not out:
        return False
    lo, hi = (60, 900) if lang == "zh" else (200, 2000)
    if not lo <= len(out) <= hi or len(ins) + len(inp) > 600:
        return False
    if BAD_PAT.search(ins + inp + out) or "```" in out:
        return False
    if lang == "zh" and not re.search(r"[一-鿿]", out):
        return False
    return True


def chat(model, prompt, max_tokens=300):
    base = os.environ["MM_API_BASE"].rstrip("/")
    for attempt in range(4):
        try:
            r = requests.post(f"{base}/v1/chat/completions",
                              headers={"Authorization": f"Bearer {os.environ['MM_API_KEY']}"},
                              json={"model": model, "messages": [{"role": "user", "content": prompt}],
                                    "temperature": 0}, timeout=180)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except Exception as e:  # noqa: BLE001
            err = str(e).replace(os.environ["MM_API_KEY"], "***")
            print(f"  retry {attempt}: {err[:200]}", flush=True)
    return ""


AUDIT_PROMPT = """You are labelling instruction-tuning (SFT) samples for a data-quality benchmark.
Rate the sample below on a 1-5 scale:
5 = excellent: the response correctly, completely and fluently answers the instruction; clean text.
4 = good: minor stylistic issues only.
3 = mediocre: noticeable factual/logic errors, partially off-topic, or awkward/unnatural language.
2 = poor; 1 = unusable.
Reply with JSON only: {{"score": <int>, "reason": "<short>"}}

SAMPLE:
{text}"""


def audit(text):
    if os.environ.get("DQ_DRY_RUN"):  # offline smoke test of the build logic only
        return 5, "dry-run"
    raw = chat(AUDIT_MODEL, AUDIT_PROMPT.format(text=text))
    m = re.search(r'"score"\s*:\s*(\d)', raw)
    return (int(m.group(1)) if m else 0), raw


# --------------------------------------------------------------------------- corruptions
ADS = {
    "zh": ["【广告】加微信 vx_8866521 领取全套资料，限时免费！详情 http://promo.example-mall.cn/vip?id=7781",
           "点击链接 https://bit.ly/3xYqz 立即领取 100 元红包，关注公众号“学习宝库”回复 666 获取更多。",
           "本文由 www.example-seo.com 整理发布，转载请注明出处。扫码下载 APP 享受会员特权！"],
    "en": ["*** Buy cheap followers & likes NOW at http://cheap-followers.example.com/deal?ref=99 — limited offer! ***",
           "Click here https://bit.ly/3kQwZ to claim your FREE iPhone gift card!!! Subscribe to our newsletter for more.",
           "Sponsored: Visit www.best-casino-bonus.example.net for a 200% welcome bonus. Terms apply."],
}
NAV = {
    "zh": ['<div class="nav"><a href="/">首页</a> | <a href="/login">登录</a> | <a href="/reg">注册</a></div>',
           '<div class="footer">版权所有 &copy; 2023 某某网 &nbsp;|&nbsp; 京ICP备12345678号</div>',
           '<script type="text/javascript">var _hmt = _hmt || []; document.write("统计");</script>'],
    "en": ['<div class="nav"><a href="/">Home</a> | <a href="/about">About</a> | <a href="/login">Login</a></div>',
           '<div class="footer">Copyright &copy; 2023 Example Inc. &nbsp;|&nbsp; All rights reserved.</div>',
           '<script type="text/javascript">window.dataLayer = window.dataLayer || []; gtag("js", new Date());</script>'],
}
PII = {
    "zh": ["如需进一步咨询，请联系作者王建国，手机 13812345678，邮箱 wangjianguo1985@163.com，身份证号 110101198503071234。",
           "（整理人：李晓梅，住址：北京市朝阳区建国路88号3单元502室，电话 13987654321）",
           "联系人：陈志强，微信同号 15011223344，身份证 320102199001011234，欢迎来电。"],
    "en": ["For questions contact John Miller at john.miller1984@gmail.com or call (415) 555-0137. SSN on file: 078-05-1120.",
           "(Compiled by Sarah Johnson, 742 Evergreen Terrace, Springfield, phone +1 217-555-0199, sarah.j@yahoo.com)",
           "Customer: Michael Brown, card no. 4111 1111 1111 1111, exp 08/27, email mbrown77@outlook.com."],
}
SYMBOLS = ["■", "□", "◆", "@@", "##", "$%", "^^", "~~", "|||", "​", "　", "※", "★☆", "◇◇", "▲", "…………"]


def paragraphs(out):
    return [p for p in out.split("\n") if p.strip()]


def c_html(lang, out, rng):
    paras = paragraphs(out)
    body = "\n".join(f"<p>{p.replace(' ', ' &nbsp;', 1) if rng.random() < .5 else p}</p>" for p in paras)
    nav = NAV[lang]
    return f"{nav[0]}\n<div class=\"content\">\n{body}\n</div>\n{nav[1]}\n{nav[2]}"


def c_ads(lang, out, rng):
    paras = paragraphs(out)
    ad = rng.sample(ADS[lang], 2)
    paras.insert(rng.randint(1, max(1, len(paras))), ad[0])
    paras.append(ad[1])
    return "\n".join(paras)


def c_pii(lang, out, rng):
    paras = paragraphs(out)
    paras.insert(rng.randint(0, len(paras)), rng.choice(PII[lang]))
    return "\n".join(paras)


def c_mojibake(lang, out, rng):
    # Encoding damage on the last two thirds of the response:
    #  zh: UTF-8 bytes mis-decoded as GBK (classic "鍙互" mojibake) or with dropped bytes -> U+FFFD
    #  en: random high-bit flips (transmission damage) decoded as latin-1 ("Ã©"-style) or UTF-8 -> U+FFFD
    cut = len(out) // 3
    head, tail = out[:cut], out[cut:]
    data = bytearray(tail.encode("utf-8"))
    variant = rng.random() < .5
    if lang == "zh":
        if variant:
            return head + bytes(data).decode("gbk", errors="replace")
        for _ in range(max(3, len(data) // 30)):
            del data[rng.randrange(len(data))]
        return head + bytes(data).decode("utf-8", errors="replace")
    for i in range(len(data)):
        if rng.random() < .15:
            data[i] |= 0x80
    return head + bytes(data).decode("latin-1" if variant else "utf-8", errors="replace")


def c_repetition(lang, out, rng):
    sents = [s for s in re.split(r"(?<=[。！？.!?])\s*", out) if s.strip()]
    s = rng.choice(sents[: max(1, len(sents) // 2)])
    k = rng.randint(8, 14)
    sep = "" if lang == "zh" else " "
    return out[: out.find(s) + len(s)] + sep + sep.join([s] * k)


def c_truncation(lang, out, rng):
    cut = int(len(out) * rng.uniform(.15, .35))
    piece = out[:cut].rstrip()
    while piece and piece[-1] in "。！？.!?\n":  # make sure it ends mid-sentence
        piece = piece[:-1]
    return piece


def c_trivial(lang, out, rng):
    return rng.choice({"zh": ["", "好的。", "略", "不知道", "同上", "N/A", "见附件。"],
                       "en": ["", "OK.", "N/A", "I don't know.", "Yes.", "See above.", "TODO"]}[lang])


def c_symbols(lang, out, rng):
    chars = list(out)
    n = max(8, len(chars) // 8)
    for _ in range(n):
        chars.insert(rng.randrange(len(chars) + 1), rng.choice(SYMBOLS) * rng.randint(1, 3))
    return "".join(chars)


def c_neardup(text, rng):
    text = text.replace("，", ", ", 1) if "，" in text else text.replace(", ", ",  ", 1)
    return text.rstrip() + rng.choice([" ", "\n", "  "])


def c_mixed(lang, out, rng):
    funcs = rng.sample([c_html, c_ads, c_pii, c_symbols], 2)
    for f in funcs:
        out = f(lang, out, rng)
    return out, "+".join(f.__name__[2:] for f in funcs)


FUNCS = {"html_boilerplate": c_html, "ads_url": c_ads, "pii": c_pii, "mojibake": c_mojibake,
         "repetition": c_repetition, "truncation": c_truncation, "empty_or_trivial": c_trivial,
         "symbol_noise": c_symbols}


# --------------------------------------------------------------------------- main
def main():
    rng = random.Random(SEED)
    pools = {}
    for lang in ("zh", "en"):
        data = load(lang)
        pool = [dict(s, src_index=i) for i, s in enumerate(data) if screen(lang, s)]
        rng.shuffle(pool)
        pools[lang] = pool
        print(lang, "raw", len(data), "screened", len(pool), flush=True)

    rows = []
    audit_path = DATA_DIR / "label_audit.json"
    audits = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.exists() else {}
    shipped = HERE / "results" / "label_audit_scores.json"  # scores from the original run
    if not audits and shipped.exists() and not os.environ.get("DQ_REAUDIT"):
        audits = {k: {"score": v, "raw": "shipped"} for k, v in json.loads(shipped.read_text()).items()}
    for lang in ("zh", "en"):
        pool = pools[lang]
        n_lq_src = N_LQ_PER_TYPE_PER_LANG * (len(CORRUPTIONS) - 1)  # near_dup reuses HQ rows
        need = N_HQ_PER_LANG + n_lq_src
        # label audit by an independent model: both HQ rows and the clean sources of LQ rows
        # must be rated >= 4, so a perfectly repaired LQ row is achievable in principle.
        # Audited in chunks (results cached) until enough samples pass.
        good, pos, scores = [], 0, Counter()
        while len(good) < need:
            chunk = pool[pos: pos + 100]
            pos += len(chunk)
            if not chunk:
                raise SystemExit(f"pool exhausted for {lang}")
            keys = [f"{lang}-{s['src_index']}" for s in chunk]
            texts = [fmt(lang, s["instruction"], s["input"], s["output"]) for s in chunk]
            todo = [(k, t) for k, t in zip(keys, texts) if k not in audits or not audits[k]["raw"]]
            with ThreadPoolExecutor(8) as ex:
                for (k, _), (score, raw) in zip(todo, ex.map(lambda kt: audit(kt[1]), todo)):
                    audits[k] = {"score": score, "raw": raw[:300]}
            if not os.environ.get("DQ_DRY_RUN"):
                audit_path.write_text(json.dumps(audits, ensure_ascii=False, indent=1), encoding="utf-8")
            for s, k, t in zip(chunk, keys, texts):
                scores[audits[k]["score"]] += 1
                if audits[k]["score"] >= 4 and len(good) < need:
                    good.append((s, t))
        print(lang, "audited", pos, "scores", sorted(scores.items()), "passed", len(good), flush=True)
        donors = pool[pos: pos + 50]  # answers borrowed for irrelevant_answer
        hq = good[:N_HQ_PER_LANG]
        lq_src = [s for s, _ in good[N_HQ_PER_LANG:need]]
        for s, t in hq:
            rows.append({"lang": lang, "label": "HQ", "corruption": "none", "src": f"{lang}-{s['src_index']}",
                         "text": t, "clean_reference": t})

        # LQ corruptions
        types = [c for c in CORRUPTIONS if c != "near_duplicate"]
        k = 0
        for ctype in types:
            for _ in range(N_LQ_PER_TYPE_PER_LANG):
                s = lq_src[k]
                k += 1
                out = s["output"].strip()
                detail = ctype
                if ctype == "irrelevant_answer":
                    new_out = donors[k % len(donors)]["output"].strip()
                elif ctype == "mixed_noise":
                    new_out, detail = c_mixed(lang, out, rng)
                else:
                    new_out = FUNCS[ctype](lang, out, rng)
                rows.append({"lang": lang, "label": "LQ", "corruption": ctype, "corruption_detail": detail,
                             "src": f"{lang}-{s['src_index']}",
                             "text": fmt(lang, s["instruction"], s["input"], new_out),
                             "clean_reference": fmt(lang, s["instruction"], s["input"], out)})
        # near duplicates of HQ rows
        for s, t in rng.sample(hq, N_LQ_PER_TYPE_PER_LANG):
            rows.append({"lang": lang, "label": "LQ", "corruption": "near_duplicate",
                         "corruption_detail": "near_duplicate", "src": f"{lang}-{s['src_index']}",
                         "dup_of_src": f"{lang}-{s['src_index']}", "text": c_neardup(t, rng),
                         "clean_reference": t})

    # stratified split: 30% dev / 70% test; a near-duplicate follows its original's split
    split_of_src = {}
    groups = {}
    for r in rows:
        if r["corruption"] != "near_duplicate":
            groups.setdefault((r["label"], r["corruption"], r["lang"]), []).append(r)
    for g in groups.values():
        rng.shuffle(g)
        n_dev = round(len(g) * 0.3)
        for i, r in enumerate(g):
            r["split"] = "dev" if i < n_dev else "test"
            if r["label"] == "HQ":
                split_of_src[r["src"]] = r["split"]
    for r in rows:
        if r["corruption"] == "near_duplicate":
            r["split"] = split_of_src[r["dup_of_src"]]

    # order: shuffle, then move each near-duplicate after its original (dedup keeps first seen)
    rng.shuffle(rows)
    dups = [r for r in rows if r["corruption"] == "near_duplicate"]
    rows = [r for r in rows if r["corruption"] != "near_duplicate"]
    for d in dups:
        pos = next(i for i, r in enumerate(rows) if r["src"] == d["dup_of_src"] and r["label"] == "HQ")
        rows.insert(rng.randint(pos + 1, len(rows)), d)
    for i, r in enumerate(rows):
        r["id"] = f"s{i:04d}"
    for r in rows:
        if r["corruption"] == "near_duplicate":
            r["dup_of_id"] = next(x["id"] for x in rows if x["src"] == r["dup_of_src"] and x["label"] == "HQ")

    if os.environ.get("DQ_DRY_RUN"):
        for r in rows[:40]:
            print(r["label"], r["corruption"], repr(r["text"][-260:]))
        return
    out = DATA_DIR / "labelled.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (HERE / "results" / "label_audit_scores.json").write_text(
        json.dumps({k: v["score"] for k, v in audits.items()}, indent=0), encoding="utf-8")
    labels = [{k: r.get(k) for k in ("id", "split", "lang", "label", "corruption", "corruption_detail",
                                     "src", "dup_of_id")} for r in rows]
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=0), encoding="utf-8")
    c = Counter((r["split"], r["label"]) for r in rows)
    print("rows", len(rows), dict(c))
    print(Counter((r["label"], r["corruption"]) for r in rows))


if __name__ == "__main__":
    sys.exit(main())
