"""Round-2 ASR data (metric 4a): 1000 utterances from the whole AISHELL-1 test set.

Round 1 sampled 400 utterances from shard 0 of 3 of the HF parquet copy
`AudioLLMs/aishell_1_zh_test`; the shards are ordered by speaker, so round 1
covered only 7 of the 20 test speakers.  Round 2 downloads all three shards
(6920 utterances, ~1.1 GB) and draws a simple random sample of 1000 with the
new seed 511142 (the round-1 400 are *not* forced in; any overlap is reported
by run_asr_round2.py).  Reference text and record format are identical to
round 1 (`answer.strip()`, same normalization at scoring time).

Speaker IDs are not in the HF copy.  They are recovered from the utterance list
of ModelScope `modelscope/speech_asr_aishell1_testsets` (aishell1_test.csv,
Apache-2.0, ~0.8 MB): a reference sentence maps to its speaker when the text
is unique; for the ~7% of sentences read by several speakers, the speaker of
the nearest preceding uniquely-mapped row in the (speaker-ordered) shard is
used if it is one of the candidates, otherwise "ambiguous".
Output: $EVAL_DATA/aishell_r2/records.jsonl (wav files are shared with round 1
under $EVAL_DATA/aishell/wav, same file names).
"""
import collections
import csv
import json
import random

import pyarrow.parquet as pq

from prepare_data import DATA, HF, RAW, fetch, write_jsonl

SEED, N = 511142, 1000
SHARDS = {s: f"datasets/AudioLLMs/aishell_1_zh_test/resolve/main/data/test-0000{s}-of-00003.parquet" for s in range(3)}
MS_CSV = ("https://www.modelscope.cn/api/v1/datasets/modelscope/speech_asr_aishell1_testsets/repo"
          "?Revision=master&FilePath=aishell1_test.csv")


def key(text):
    return "".join(text.split())


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / "ms").mkdir(exist_ok=True)
    for s, rel in SHARDS.items():
        fetch(f"{HF}/{rel}", RAW / f"aishell_test{s}.parquet")
    fetch(MS_CSV, RAW / "ms" / "aishell1_test.csv")
    speakers = collections.defaultdict(set)
    with open(RAW / "ms" / "aishell1_test.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            speakers[key(r["Text:LABEL"])].add(r["Audio:FILE"].split("/")[-2])

    tables = {s: pq.read_table(RAW / f"aishell_test{s}.parquet") for s in SHARDS}
    pool, spk_of = [], {}
    for s, t in tables.items():
        last = None
        for i, a in enumerate(t.column("answer").to_pylist()):
            cands = speakers.get(key(a), set())
            if len(cands) == 1:
                last = spk = next(iter(cands))
            else:
                spk = last if last in cands else "ambiguous"
            pool.append((s, i))
            spk_of[(s, i)] = spk
    picked = sorted(random.Random(SEED).sample(pool, N))
    out, wavdir = DATA / "aishell_r2", DATA / "aishell" / "wav"
    out.mkdir(parents=True, exist_ok=True)
    wavdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for s, i in picked:
        rec = tables[s].slice(i, 1).to_pylist()[0]
        wav = wavdir / f"aishell1_test{s}_{i:05d}.wav"
        if not wav.exists():
            wav.write_bytes(rec["context"]["bytes"])
        rows.append({"dataset": "aishell1", "recording_id": f"test{s}_{i:05d}", "audio_path": str(wav),
                     "language": "zh", "split": "test", "text": rec["answer"].strip(),
                     "speaker": spk_of[(s, i)],
                     "recognition_scope": {"mode": "full_audio"}, "segmentation": "preserve"})
    write_jsonl(out / "records.jsonl", rows)
    print("pool", len(pool), "speakers", collections.Counter(r["speaker"] for r in rows))


if __name__ == "__main__":
    main()
