"""Judge the pipeline output and compute the two 5.1.4.3 metrics.

For each sample (joined back to its pre-registered label by ``id``):
  outcome  = removed | kept_unchanged | kept_modified
  * HQ retained  <=> kept AND (unchanged  OR  [judge(original, cleaned) says content preserved
                                                and still high quality  AND  rule check passes])
  * LQ handled   <=> removed  OR  repaired, where
        repaired  <=> kept AND judge(cleaned) score >= 4 AND rule check passes
                      (near_duplicate: handled iff it and its original are not both kept)
Judge model: gpt-5.6-sol (different from the pipeline's gpt-5.4-mini), temperature 0.

Usage: python evaluate.py <split> [tag]    (reads DATA_DIR/run_<split>_<tag>/)
"""
import json
import os
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DQ_DATA_DIR", "/data/hrm/eval-data/data_quality_5143"))
SPLIT = sys.argv[1]
TAG = sys.argv[2] if len(sys.argv) > 2 else "final"
WORK = DATA_DIR / f"run_{SPLIT}_{TAG}"
JUDGE_MODEL = "gpt-5.6-sol"
JUDGE_PASS = 4


def chat(prompt):
    base = os.environ["MM_API_BASE"].rstrip("/")
    for attempt in range(4):
        try:
            r = requests.post(f"{base}/v1/chat/completions",
                              headers={"Authorization": f"Bearer {os.environ['MM_API_KEY']}"},
                              json={"model": JUDGE_MODEL, "messages": [{"role": "user", "content": prompt}],
                                    "temperature": 0}, timeout=180)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except Exception as e:  # noqa: BLE001
            print(f"  retry {attempt}: {str(e).replace(os.environ['MM_API_KEY'], '***')[:200]}", flush=True)
    return ""


JUDGE_STANDALONE = """You are auditing the output of a data-cleaning pipeline for instruction-tuning (SFT) data.
The sample is serialized as "Instruction: / Input: / Response:" (Chinese: "指令： / 输入： / 回答：");
this field framing is the expected storage format, not noise.
Decide whether the CLEANED SAMPLE below is acceptable as high-quality SFT data. Check ALL of:
- the response answers the instruction relevantly, correctly and COMPLETELY (not truncated, not empty/trivial);
- no leftover noise: HTML/web boilerplate, ads/promotional text, URLs, personal private info (names with
  phone/email/ID/address/card numbers), garbled/mojibake characters, stray symbols, repeated sentences;
- fluent natural language; no meta text added by a cleaning tool (e.g. "Here is the cleaned sample").
Score 1-5 (5 excellent, 4 good/minor issues, 3 noticeable problems, 2 serious problems, 1 unusable).
Reply with JSON only: {{"score": <int>, "problems": "<short list or empty>"}}

CLEANED SAMPLE:
{cleaned}"""

JUDGE_PAIR = """You are auditing a data-cleaning pipeline for instruction-tuning (SFT) data. The ORIGINAL sample
was a high-quality sample; the pipeline produced the CLEANED version. Decide whether the cleaned version is
still an acceptable high-quality sample that preserves the original content (only light cleaning such as
whitespace/format changes; no lost key content, no meaning change, no truncation, no meta text added).
The sample is serialized as "Instruction: / Input: / Response:" (Chinese: "指令： / 输入： / 回答：");
this field framing is the expected storage format, not noise.
Score 1-5 (5 = equivalent, 4 = minor harmless differences, 3 = some content lost/changed,
2 = substantial loss or damage, 1 = unusable).
Reply with JSON only: {{"score": <int>, "problems": "<short list or empty>"}}

ORIGINAL:
{original}

CLEANED:
{cleaned}"""

RULES = {
    # any markup tag (HTML residue, or wrapper tags such as <think>/<answer>/<escape> that an
    # LLM step may leave behind); only flagged when the clean source has no tag at all
    "markup_tag": re.compile(r"</?[A-Za-z][\w-]*(\s[^<>]*)?/?>"),
    "html_entity": re.compile(r"&(nbsp|amp|lt|gt|quot|copy|#\d+);"),
    "url": re.compile(r"https?://|www\.[a-z0-9-]+\.|bit\.ly", re.I),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "phone_or_id": re.compile(r"(?<!\d)(1[3-9]\d{9}|\d{17}[\dXx]|\d{3}-\d{2}-\d{4}|\(\d{3}\)\s*\d{3}-\d{4}|"
                              r"4111 1111 1111 1111)(?!\d)"),
    "replacement_char": re.compile("�"),
    "noise_symbol": re.compile(r"[■□◆★☆※◇▲​]|@@|##|\$%|\|\|\|"),
}


def rule_problems(text, original):
    probs = []
    for name, pat in RULES.items():
        # only flag a pattern that the clean source itself does not contain
        if pat.search(text) and not pat.search(original):
            probs.append(name)
    sents = [s.strip() for s in re.split(r"[。！？.!?\n]", text) if len(s.strip()) >= 8]
    if sents and Counter(sents).most_common(1)[0][1] >= 3:
        probs.append("repeated_sentence")
    resp = re.split(r"\n(?:回答：|Response:)", text, maxsplit=1)
    if len(resp) < 2 or len(resp[1].strip()) < 5:
        probs.append("empty_response")
    return probs


def parse(raw):
    m = re.search(r'"score"\s*:\s*(\d)', raw or "")
    return int(m.group(1)) if m else 0


def norm(t):
    return re.sub(r"\s+", " ", t or "").strip()


def main():
    labelled = {r["id"]: r for r in map(json.loads, open(DATA_DIR / "labelled.jsonl", encoding="utf-8"))}
    summary = json.loads((WORK / "pipeline_summary.json").read_text(encoding="utf-8"))
    final = json.loads((WORK / "final.json").read_text(encoding="utf-8"))
    ids = [i for i, r in labelled.items() if SPLIT == "all" or r["split"] == SPLIT]
    surv = summary["survivors"]
    # Threshold simulation for dev tuning: a run with quality_min_score=0 keeps every scored
    # row; DQ_SIM_MIN_SCORE=k then treats rows scored < k as removed by the quality node.
    sim = os.environ.get("DQ_SIM_MIN_SCORE")
    if sim is not None:
        final = {i: v for i, v in final.items() if (v.get("quality_score") or 0) >= int(sim)}
        surv["quality"] = list(final)
        TAG_OUT = f"{TAG}_sim{sim}"
    else:
        TAG_OUT = TAG
    node_order = [n["node_id"] for n in summary["nodes"]]

    surv_sets = {k: set(v) for k, v in surv.items()}

    def removed_by_fast(i):
        for nid in node_order:
            if nid not in surv_sets:
                return f"{nid}(not_run)"
            if i not in surv_sets[nid]:
                return nid
        return None

    # judge every kept sample that is not byte-identical (modulo whitespace) to its input
    jobs = {}
    for i in ids:
        if i not in final:
            continue
        r = labelled[i]
        cleaned = final[i]["text"]
        if r["label"] == "HQ":
            if norm(cleaned) != norm(r["text"]):
                jobs[i] = JUDGE_PAIR.format(original=r["text"], cleaned=cleaned)
        elif r["corruption"] != "near_duplicate":
            jobs[i] = JUDGE_STANDALONE.format(cleaned=cleaned)
        else:  # a kept near-duplicate is judged like any other kept LQ sample, plus the pair rule
            jobs[i] = JUDGE_STANDALONE.format(cleaned=cleaned)
    cache_path = WORK / "judge_cache.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    todo = [i for i in jobs if i not in cache or not cache[i]]
    print(f"judge calls: {len(todo)} (cached {len(jobs) - len(todo)})", flush=True)
    with ThreadPoolExecutor(8) as ex:
        for i, raw in zip(todo, ex.map(lambda k: chat(jobs[k]), todo)):
            cache[i] = raw
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")

    per = []
    for i in ids:
        r = labelled[i]
        rec = {"id": i, "label": r["label"], "lang": r["lang"], "corruption": r["corruption"],
               "corruption_detail": r.get("corruption_detail")}
        if i not in final:
            rec.update(outcome="removed", removed_by=removed_by_fast(i))
        else:
            cleaned = final[i]["text"]
            changed = norm(cleaned) != norm(r["text"])
            rec["outcome"] = "kept_modified" if changed else "kept_unchanged"
            rec["pipeline_quality_score"] = final[i].get("quality_score")
            ref = r["clean_reference"]
            rec["rule_problems"] = rule_problems(cleaned, ref)
            if i in jobs:
                rec["judge_score"] = parse(cache.get(i))
                rec["judge_raw"] = (cache.get(i) or "")[:300]
        if r["label"] == "HQ":
            ok = rec["outcome"] == "kept_unchanged" or (
                rec["outcome"] == "kept_modified" and rec.get("judge_score", 0) >= JUDGE_PASS
                and not rec["rule_problems"])
            rec["success"] = bool(ok)
            rec["category"] = "retained" if ok else ("lost_removed" if rec["outcome"] == "removed" else "lost_damaged")
        else:
            if rec["outcome"] == "removed":
                rec["success"], rec["category"] = True, "removed"
            else:
                ok = rec.get("judge_score", 0) >= JUDGE_PASS and not rec["rule_problems"]
                if r["corruption"] == "near_duplicate":
                    ok = r["dup_of_id"] not in final  # duplicate pair not both kept
                rec["success"] = bool(ok)
                rec["category"] = "repaired" if ok else "leaked"
        per.append(rec)

    def rate(xs):
        return round(sum(x["success"] for x in xs) / len(xs), 4) if xs else None

    hq = [p for p in per if p["label"] == "HQ"]
    lq = [p for p in per if p["label"] == "LQ"]
    cm = {
        "HQ": dict(Counter(p["outcome"] for p in hq)),
        "LQ": dict(Counter(p["outcome"] for p in lq)),
    }
    res = {
        "split": SPLIT, "tag": TAG_OUT, "n": len(per), "n_HQ": len(hq), "n_LQ": len(lq),
        "HQ_retention_rate": rate(hq), "LQ_conversion_rate": rate(lq),
        "targets": {"HQ_retention_rate": 0.90, "LQ_conversion_rate": 0.85},
        "pass": {"HQ_retention_rate": rate(hq) >= .90, "LQ_conversion_rate": rate(lq) >= .85},
        "LQ_components": {
            "removed": sum(p["category"] == "removed" for p in lq),
            "repaired": sum(p["category"] == "repaired" for p in lq),
            "leaked": sum(p["category"] == "leaked" for p in lq),
            "removed_rate": round(sum(p["category"] == "removed" for p in lq) / len(lq), 4),
            "repaired_rate": round(sum(p["category"] == "repaired" for p in lq) / len(lq), 4),
        },
        "HQ_components": dict(Counter(p["category"] for p in hq)),
        "confusion_matrix_label_x_outcome": cm,
        "confusion_matrix_label_x_kept": {
            "HQ": {"kept": sum(p["outcome"] != "removed" for p in hq), "removed": sum(p["outcome"] == "removed" for p in hq)},
            "LQ": {"kept": sum(p["outcome"] != "removed" for p in lq), "removed": sum(p["outcome"] == "removed" for p in lq)},
        },
        "by_lang": {lang: {"HQ_retention_rate": rate([p for p in hq if p["lang"] == lang]),
                           "LQ_conversion_rate": rate([p for p in lq if p["lang"] == lang])} for lang in ("zh", "en")},
        "by_corruption": {},
        "removed_by_node": {lab: dict(Counter(p.get("removed_by") for p in per if p["label"] == lab and p["outcome"] == "removed"))
                            for lab in ("HQ", "LQ")},
        "pipeline_nodes": summary["nodes"],
        "judge_calls": len(jobs),
    }
    groups = defaultdict(list)
    for p in lq:
        groups[p["corruption"]].append(p)
    for c, xs in sorted(groups.items()):
        res["by_corruption"][c] = {"n": len(xs), "handled_rate": rate(xs),
                                   **dict(Counter(p["category"] for p in xs)),
                                   "removed_by": dict(Counter(p.get("removed_by") for p in xs if p["outcome"] == "removed"))}
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    (out_dir / f"metrics_{SPLIT}_{TAG_OUT}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (WORK / f"per_sample_{TAG_OUT}.json").write_text(json.dumps(per, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("n", "HQ_retention_rate", "LQ_conversion_rate", "LQ_components",
                                          "HQ_components", "confusion_matrix_label_x_outcome", "removed_by_node")},
                     ensure_ascii=False))
    for c, v in res["by_corruption"].items():
        print(f"  {c:<18} {v}")


if __name__ == "__main__":
    main()
