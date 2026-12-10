"""Metric 4a: ASR error rate through the harness DAG.

DAG:  SpeechInputPreparer -> SpeechSegmentGenerator(webrtc) -> Speech2TextGenerator(APIASRServing)
      -> BenchmarkErrorRateEvaluator(chinese_script="none")        [node score]
      -> BenchmarkErrorRateEvaluator(chinese_script="simplified")  [node score_s, zh only]
The evaluator writes, per recording, basic/normalized CER and WER counts into
``speech_result.scores``; this script sums them into a corpus error rate
(sum of S+D+I over sum of reference units), which is the standard definition.

Usage:  python run_asr.py aishell|librispeech <asr_model> [limit]
        python run_asr.py aishell|librispeech <asr_model> --rescore
--rescore re-runs only the scoring nodes (same harness DAG engine) on the ASR
node output of a previous full run, without calling the ASR API again.
"""
import json
import random
import sys

import harness_env as H

CORPUS, MODEL = sys.argv[1], sys.argv[2]
RESCORE = len(sys.argv) > 3 and sys.argv[3] == "--rescore"
LIMIT = int(sys.argv[3]) if len(sys.argv) > 3 and not RESCORE else None
LANG = {"aishell": "zh", "librispeech": "en"}[CORPUS]
METRIC = {"zh": "cer", "en": "wer"}[LANG]
tag = f"asr_{CORPUS}_{MODEL.replace('/', '_')}" + (f"_n{LIMIT}" if LIMIT else "")
WORK = H.DATA / "runs" / tag


def scorers(parent):
    nodes = [H.op("score", "BenchmarkErrorRateEvaluator", {"tokenizer_cache_dir": str(WORK / "jieba_cache")},
                  {"input_record_key": "speech_result"})]
    if LANG == "zh":
        nodes.append(H.op("score_s", "BenchmarkErrorRateEvaluator",
                          {"tokenizer_cache_dir": str(WORK / "jieba_cache"), "chinese_script": "simplified"},
                          {"input_record_key": "speech_result"}))
    edges = [{"source": parent, "target": n["id"]} for n in nodes] if parent else []
    return nodes, edges


if RESCORE:
    asr_out = sorted((WORK / "cache").glob(f"{tag}_*_output/nodes/asr/*.jsonl"))[-1]
    records = [json.loads(l) for l in open(asr_out, encoding="utf-8")]
    H.init_harness(WORK / "rescore")
    ds = H.dataset(f"{CORPUS}_asr_output", records)
    ops, edges = scorers(None)
    result, nodes = H.execute(tag + "_rescore", ds, ops, edges)
    asr_nodes = json.loads((H.RESULTS / f"{tag}.json").read_text())["nodes"] if (H.RESULTS / f"{tag}.json").exists() else {}
else:
    records = [json.loads(l) for l in open(H.DATA / CORPUS / "records.jsonl", encoding="utf-8")]
    if LIMIT:
        records = records[:LIMIT]
    H.init_harness(WORK)
    asr = H.asr_serving("asr", MODEL, LANG)
    ds = H.dataset(f"{CORPUS}_records", records)
    ops, edges = scorers("asr")
    result, nodes = H.execute(tag, ds, [
        H.op("prep", "SpeechInputPreparer", {
            "output_dir": str(WORK / "prep"), "channel_mode": "select", "channel_indices": [0],
            "recognition_scope": {"mode": "full_audio"}, "segmentation": "preserve",
            "evaluation": "reference"}),
        H.op("seg", "SpeechSegmentGenerator", {"output_dir": str(WORK / "clips"), "backend": "webrtc"}),
        H.op("asr", "Speech2TextGenerator", {
            "llm_serving": asr, "system_prompt": "", "validate_inputs": True, "keep_empty_transcripts": True,
            "strict": True, "retry_on_abnormal": True},
            {"input_record_key": "speech_result", "output_transport_dir": str(WORK / "asr_transport"),
             "output_progress_dir": str(WORK / "progress_asr")}),
        *ops,
    ], [{"source": "prep", "target": "seg"}, {"source": "seg", "target": "asr"}, *edges])
    asr_nodes = {}

if any(nodes.get(n["id"], {}).get("status") != "completed" for n in ops):
    sys.exit(f"pipeline failed: {result['status']}")


def summarize(rows):
    per_utt, totals = [], {v: dict(substitutions=0, deletions=0, insertions=0, errors=0, reference_units=0)
                           for v in ("basic", "normalized")}
    for r in rows:
        sr = r["speech_result"]
        for v in totals:
            for k in totals[v]:
                totals[v][k] += sr["scores"][v][METRIC][k]
        per_utt.append({"recording_id": sr["source_record"]["recording_id"],
                        "reference": " ".join(b["text"] for b in sr["blocks"]),
                        "hypothesis": " ".join(b["transcript"] for b in sr["blocks"]),
                        "errors": sr["scores"]["normalized"][METRIC]["errors"],
                        "ref_units": sr["scores"]["normalized"][METRIC]["reference_units"]})
    for v in totals:
        totals[v]["rate"] = totals[v]["errors"] / totals[v]["reference_units"]
    # 95% CI: bootstrap over utterances, corpus-level rate recomputed per resample.
    rng = random.Random(0)
    errs = [u["errors"] for u in per_utt]
    refs = [u["ref_units"] for u in per_utt]
    boots = []
    for _ in range(2000):
        idx = [rng.randrange(len(errs)) for _ in errs]
        boots.append(sum(errs[i] for i in idx) / sum(refs[i] for i in idx))
    boots.sort()
    # Share of errors caused by near-empty / truncated outputs (>=50% of the reference deleted).
    trunc = [u for u in per_utt if u["ref_units"] and len(u["hypothesis"].strip("。. ")) < 0.5 * u["ref_units"]]
    return per_utt, {
        "corpus_rate_normalized": totals["normalized"]["rate"],
        "corpus_rate_basic": totals["basic"]["rate"],
        "ci95_normalized": [boots[49], boots[1949]],
        "counts": totals,
        "utterances_with_errors": sum(1 for e in errs if e),
        "truncated_or_empty_outputs": {"n": len(trunc), "errors": sum(u["errors"] for u in trunc),
                                       "ids": [u["recording_id"] for u in trunc]},
    }


per_utt, plain = summarize(H.rows_of(nodes["score"]))
summary = {
    "requirement": "5.1.1.1.4 (4) speech transcription error rate <= 5%",
    "corpus": CORPUS, "language": LANG, "metric": METRIC.upper(), "asr_model": MODEL,
    "utterances_in": len(records), "utterances_scored": len(per_utt),
    "scoring_default": plain,
}
primary = plain
if "score_s" in nodes:
    per_utt_s, simp = summarize(H.rows_of(nodes["score_s"]))
    summary["scoring_simplified_chinese"] = simp
    primary, per_utt = simp, per_utt_s
summary["primary"] = "scoring_simplified_chinese" if LANG == "zh" else "scoring_default"
summary["primary_rate"] = primary["corpus_rate_normalized"]
summary["pass"] = primary["corpus_rate_normalized"] <= 0.05
summary["nodes"] = {**asr_nodes, **H.node_summary(nodes)}
print(json.dumps({k: v for k, v in summary.items() if k != "nodes"}, ensure_ascii=False, indent=1))
H.dump(f"{tag}.json", summary)
(H.RESULTS / f"{tag}_per_utt.jsonl").write_text(
    "\n".join(json.dumps(u, ensure_ascii=False) for u in per_utt) + "\n", encoding="utf-8")
