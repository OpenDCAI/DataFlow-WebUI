"""Metric 4a, round 2: 1000 AISHELL-1 test utterances, fixed Speech2TextGenerator.

Same harness DAG and scoring as run_asr.py (round 1):
  SpeechInputPreparer -> SpeechSegmentGenerator(webrtc, preserve)
  -> Speech2TextGenerator(APIASRServing, retry_on_abnormal=True)
  -> BenchmarkErrorRateEvaluator(chinese_script="none" | "simplified")
The fixed operator also retries empty / implausibly short transcripts once and
keeps the first attempt in each segment (``default_transcript``).  A second,
scoring-only harness DAG re-scores those first attempts, which gives the
"without the fix" number from the same API run, with no extra ASR calls.

Usage:  python run_asr_round2.py <asr_model> [limit]
Outputs results/asr_round2_aishell_<model>.json and ..._per_utt.jsonl
"""
import collections
import copy
import json
import random
import sys

import harness_env as H

MODEL = sys.argv[1]
LIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else None
tag = f"asr_round2_aishell_{MODEL.replace('/', '_')}" + (f"_n{LIMIT}" if LIMIT else "")
WORK = H.DATA / "runs" / tag
records = [json.loads(l) for l in open(H.DATA / "aishell_r2" / "records.jsonl", encoding="utf-8")]
if LIMIT:
    records = records[:LIMIT]
speaker_of = {r["recording_id"]: r["speaker"] for r in records}
inputs = [{k: v for k, v in r.items() if k != "speaker"} for r in records]


def scorers(parent, suffix=""):
    cache = str(WORK / "jieba_cache")
    nodes = [H.op("score" + suffix, "BenchmarkErrorRateEvaluator", {"tokenizer_cache_dir": cache},
                  {"input_record_key": "speech_result"}),
             H.op("score_s" + suffix, "BenchmarkErrorRateEvaluator",
                  {"tokenizer_cache_dir": cache, "chinese_script": "simplified"},
                  {"input_record_key": "speech_result"})]
    return nodes, ([{"source": parent, "target": n["id"]} for n in nodes] if parent else [])


H.init_harness(WORK)
asr = H.asr_serving("asr", MODEL, "zh")
ops, edges = scorers("asr")
result, nodes = H.execute(tag, H.dataset("aishell_r2_records", inputs), [
    H.op("prep", "SpeechInputPreparer", {
        "output_dir": str(WORK / "prep"), "channel_mode": "select", "channel_indices": [0],
        "recognition_scope": {"mode": "full_audio"}, "segmentation": "preserve", "evaluation": "reference"}),
    H.op("seg", "SpeechSegmentGenerator", {"output_dir": str(WORK / "clips"), "backend": "webrtc"}),
    H.op("asr", "Speech2TextGenerator", {
        "llm_serving": asr, "system_prompt": "", "validate_inputs": True, "keep_empty_transcripts": True,
        "strict": True, "retry_on_abnormal": True},
        {"input_record_key": "speech_result", "output_transport_dir": str(WORK / "asr_transport"),
         "output_progress_dir": str(WORK / "progress_asr")}),
    *ops,
], [{"source": "prep", "target": "seg"}, {"source": "seg", "target": "asr"}, *edges])
if any(nodes.get(n["id"], {}).get("status") != "completed" for n in ops):
    sys.exit(f"pipeline failed: {result['status']}")

# ---- retry evidence + first-attempt ("without fix") re-scoring through the harness
asr_rows = H.rows_of(nodes["asr"])
retries, first_rows = [], []
for row in asr_rows:
    sr = row["speech_result"]
    for seg in sr["segments"]:
        if seg.get("default_flagged"):
            retries.append({"recording_id": sr["source_record"]["recording_id"],
                            "reason": seg.get("abnormal_reason"), "duration_seconds": seg["duration_seconds"],
                            "retry_triggered": seg["retry_triggered"], "first": seg["default_transcript"],
                            "retry": seg["retry_transcript"], "selected": seg["transcript"],
                            "still_flagged": seg["selected_flagged"]})
    first = copy.deepcopy(row)
    for seg in first["speech_result"]["segments"]:
        seg["transcript"] = seg["default_transcript"]
    first_rows.append(first)
f_ops, _ = scorers(None, "_first")
_, f_nodes = H.execute(tag + "_first_attempt", H.dataset("aishell_r2_first_attempt", first_rows), f_ops, [])
if any(f_nodes.get(n["id"], {}).get("status") != "completed" for n in f_ops):
    sys.exit("first-attempt scoring failed")


def bootstrap(errs, refs, n=2000, seed=0):
    rng = random.Random(seed)
    boots = sorted(sum(errs[i] for i in idx) / sum(refs[i] for i in idx)
                   for idx in ([rng.randrange(len(errs)) for _ in errs] for _ in range(n)))
    return [boots[int(0.025 * n) - 1], boots[int(0.975 * n) - 1]]


def summarize(rows):
    per_utt, totals = [], {v: dict(substitutions=0, deletions=0, insertions=0, errors=0, reference_units=0)
                           for v in ("basic", "normalized")}
    for r in rows:
        sr = r["speech_result"]
        for v in totals:
            for k in totals[v]:
                totals[v][k] += sr["scores"][v]["cer"][k]
        rid = sr["source_record"]["recording_id"]
        per_utt.append({"recording_id": rid, "speaker": speaker_of[rid],
                        "reference": " ".join(b["text"] for b in sr["blocks"]),
                        "hypothesis": " ".join(b["transcript"] for b in sr["blocks"]),
                        "errors": sr["scores"]["normalized"]["cer"]["errors"],
                        "ref_units": sr["scores"]["normalized"]["cer"]["reference_units"]})
    for v in totals:
        totals[v]["rate"] = totals[v]["errors"] / totals[v]["reference_units"]
    errs, refs = [u["errors"] for u in per_utt], [u["ref_units"] for u in per_utt]
    # Same definition as round 1: output shorter than half the reference (empty or truncated).
    trunc = [u for u in per_utt if u["ref_units"] and len(u["hypothesis"].strip("。. ")) < 0.5 * u["ref_units"]]
    by_spk = collections.defaultdict(lambda: [0, 0, 0])
    for u in per_utt:
        s = by_spk[u["speaker"]]
        s[0] += u["errors"]; s[1] += u["ref_units"]; s[2] += 1
    t_err = sum(u["errors"] for u in trunc)
    return per_utt, {
        "corpus_rate_normalized": totals["normalized"]["rate"],
        "corpus_rate_basic": totals["basic"]["rate"],
        "ci95_normalized": bootstrap(errs, refs),
        "counts": totals,
        "utterances_with_errors": sum(1 for e in errs if e),
        "truncated_or_empty_outputs": {
            "n": len(trunc), "errors": t_err, "share_of_all_errors": t_err / max(1, sum(errs)),
            "ids": [u["recording_id"] for u in trunc]},
        "corpus_rate_excluding_truncated": (sum(errs) - t_err) / (sum(refs) - sum(u["ref_units"] for u in trunc)),
        "per_speaker": {k: {"utterances": v[2], "errors": v[0], "ref_units": v[1], "cer": v[0] / v[1]}
                        for k, v in sorted(by_spk.items())},
    }


views = {}
for label, node_map, plain_id, simp_id in (("with_retry_fix", nodes, "score", "score_s"),
                                          ("first_attempt_only", f_nodes, "score_first", "score_s_first")):
    _, plain = summarize(H.rows_of(node_map[plain_id]))
    per_utt, simp = summarize(H.rows_of(node_map[simp_id]))
    views[label] = {"scoring_default": plain, "scoring_simplified_chinese": simp, "_per_utt": per_utt}

r1_ids = set()
r1 = H.DATA / "aishell" / "records.jsonl"
if r1.exists():
    r1_ids = {json.loads(l)["recording_id"] for l in open(r1, encoding="utf-8")}
main = views["with_retry_fix"]["scoring_simplified_chinese"]
spk = main["per_speaker"]
summary = {
    "requirement": "5.1.1.1.4 (4) speech transcription error rate <= 5%",
    "round": 2, "corpus": "AISHELL-1 test (HF AudioLLMs/aishell_1_zh_test, all 3 shards, 6920 utts)",
    "sampling": "simple random sample, seed 511142 (prepare_asr_round2.py)",
    "language": "zh", "metric": "CER", "asr_model": MODEL,
    "utterances_in": len(records), "utterances_scored": sum(v["utterances"] for v in spk.values()),
    "speakers": len(spk), "overlap_with_round1_sample": len(r1_ids & set(speaker_of)),
    "primary": "with_retry_fix.scoring_simplified_chinese",
    "primary_rate": main["corpus_rate_normalized"], "primary_ci95": main["ci95_normalized"],
    "pass_point_estimate": main["corpus_rate_normalized"] <= 0.05,
    "pass_ci_upper": main["ci95_normalized"][1] <= 0.05,
    "per_speaker_cer_range": [min(v["cer"] for v in spk.values()), max(v["cer"] for v in spk.values())],
    "retry": {"flagged": len(retries), "by_reason": dict(collections.Counter(r["reason"] for r in retries)),
              "retried": sum(r["retry_triggered"] for r in retries),
              "changed_output": sum(r["selected"] != r["first"] for r in retries),
              "still_flagged_after_retry": sum(bool(r["still_flagged"]) for r in retries),
              "items": retries},
    "api_calls_asr": len(records) + sum(r["retry_triggered"] for r in retries),
    "views": {k: {kk: vv for kk, vv in v.items() if kk != "_per_utt"} for k, v in views.items()},
    "nodes": {**H.node_summary(nodes), **H.node_summary(f_nodes)},
}
print(json.dumps({k: v for k, v in summary.items() if k not in ("nodes", "views", "retry")}, ensure_ascii=False, indent=1))
print(json.dumps({k: v for k, v in summary["retry"].items() if k != "items"}, ensure_ascii=False))
H.dump(f"{tag}.json", summary)
first = {u["recording_id"]: u["hypothesis"] for u in views["first_attempt_only"]["_per_utt"]}
(H.RESULTS / f"{tag}_per_utt.jsonl").write_text("\n".join(
    json.dumps({**u, "first_attempt_hypothesis": first[u["recording_id"]]}, ensure_ascii=False)
    for u in views["with_retry_fix"]["_per_utt"]) + "\n", encoding="utf-8")
