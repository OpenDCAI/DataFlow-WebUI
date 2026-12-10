# 5.1.5.3 Audio ↔ Text Conversion — Speech Recognition Evaluation (CER / WER)

This directory covers the transcription-error part of requirement **5.1.5.3**:
running the platform's speech pipeline over public speech benchmarks and
reporting character error rate (CER) and word error rate (WER).

| File | Content |
|---|---|
| `run_hf_benchmark.py` | Entry point: fetch benchmark, extract audio, run pipeline, aggregate CER/WER |
| `README.md` | Chinese version |
| `README.en.md` | This file |

Raw audio corpora and the benchmark itself are **not bundled**; they are delivered under
an authorized access agreement on Hugging Face. See section "Delivery manifest" for revisions.

---

## Results

| Metric | Target | Result | Status |
|---|---|---:|---|
| Chinese CER | < 4% | **3.7998%** (15,927 / 419,154 characters) | Pass |
| Overall CER | < 4% | **2.5639%** (22,997 / 896,950 characters) | Pass |
| English WER | reference | 3.7543% (4,186 / 111,499 words) | Reference |
| Dialect subset CER | auxiliary | 1.1271% | Reference |

> These figures were measured with `Qwen3-ASR-1.7B` over the `speech_bench` benchmark
> (44.9224 hours, 19,590 audio records, 27,484 ASR segments, 36,628 source references).
> They come from Section 3.12 of the acceptance report; the summary files live in the
> `speech_bench` delivery repository.

---

## Metric definitions

- **CER (character error rate)**: align hypothesis against reference at character level,
  `CER = (substitutions + deletions + insertions) / reference characters`.
  Characters are the unit for Chinese — the standard algorithm for AISHELL and similar benchmarks.
- **WER (word error rate)**: same formula, word-level unit, used for English.
- **Overall CER**: errors and reference units are summed across all recordings first,
  then divided. This is a **character-weighted micro-average**, not the arithmetic mean of
  per-recording rates. Long recordings carry proportionally more weight, matching the corpus composition.
- **Two variants**:
  - `basic`: raw text comparison.
  - `normalized`: text normalization first (strip punctuation, unify full/half-width,
    normalize number formats, traditional→simplified), then compare.
    The report's headline figures use `normalized`.

---

## Data organization

The benchmark is partitioned into 11 source datasets. Each has a fixed input policy:

| Dataset | Language | Recognition scope | Segmentation |
|---|---|---|---|
| `aishell1` | Chinese | full audio | preserve utterances |
| `childmandarin_test` | Chinese | full audio | preserve utterances |
| `kespeech_mandarin` | Chinese | full audio | preserve utterances |
| `kespeech_dialect` | Chinese (8 Mandarin sub-dialects) | full audio | preserve utterances |
| `aishell4` | Chinese (far-field meeting) | full audio | split on pauses |
| `magicdata_ramc` | Chinese (spontaneous dialogue) | full audio | split on pauses |
| `seniortalk_test` | Chinese (elderly dialogue) | full audio | split on pauses |
| `alimeeting_near` | Chinese (meeting, near-field personal track) | target speaker | split on pauses |
| `ami_official_test` | English (meeting) | target speaker | split on pauses |
| `librispeech_test-clean` | English (audiobook) | full audio | preserve utterances |
| `librispeech_test-other` | English (audiobook) | full audio | preserve utterances |

`recognition_scope` and `segmentation` are defined in the script's `POLICIES` constant.

**Multiple references**: one recording may carry several references (different annotation
versions or different tracks). Each reference has its own sample interval
(`start_sample` / `end_sample`), and scoring is applied to the matching segment.

---

## Benchmark data format

The delivery package uses the `source-asr-reference-v1` schema:

| File | Content |
|---|---|
| `asr.jsonl` | Main manifest: audio refs, preprocessing params, time base, transcript segments, source references, scoring blocks |
| `units.jsonl` | Statistical units and `selected_seconds` (duration source of truth, to avoid double counting) |
| `audio_manifest.jsonl` | Audio id, SHA-256, sample rate, channels, frame count, format |
| `audio_archive_index.jsonl` | Audio → archive path mapping |
| `archive_manifest.jsonl`, `checksums.json` | Integrity checks |
| `human_review_records.json` | Human review records |
| `audio_archives/` | Audio archives (TAR) |

`audio_id`, `record_id`, `segment_id` and `scoring_blocks` link audio, transcripts,
references and scores together.

**The script validates strictly on read** (`validate_release`) and fails loudly rather than
continuing on a mismatch:

- schema version must be current;
- audio paths must be relative, with no `..` and no backslashes (path-traversal guard);
- audio SHA-256 must be 64 hex chars and is **verified byte-for-byte after extraction**;
  a mismatch deletes the file and raises;
- sample rate, channels and frame count must be positive integers;
- the time base must be `normalized_input_16k`;
- reference intervals must lie within valid bounds.

This guarantees the reported CER corresponds to the audio that was actually delivered,
not to misaligned data.

---

## Recognition configuration

| Item | Setting |
|---|---|
| Model | `Qwen3-ASR-1.7B` (default; `--model-name` accepts any name the server understands) |
| Input format | Resampled to 16 kHz mono PCM |
| Channel handling | Direct mono / select a named channel / ffmpeg downmix, per delivery metadata |
| Long recordings | Split on audio or VAD pauses, transcribed segment by segment |
| Abnormal output | Over-long output retried once with repetition penalty 1.1 (`qwen` protocol only) |
| Response protocol | `qwen` (strips ASR prefixes, enables repetition-penalty retries) or `plain` (OpenAI-style) |

---

## Running

### Prerequisites

1. Set two environment variables (**environment only — never written to any file**):
   - `DF_ASR_API_URL`: ASR transcription endpoint
   - `DF_ASR_API_KEY`: key for that endpoint (use `local` for an unauthenticated local service)
2. `ffmpeg` and `ffprobe` on `PATH`.
3. Python dependency: `pip install huggingface_hub` (HF mode only).
4. The pipeline under test, `SpeechBenchmarkPipeline`, lives in the multimodal operator
   repository **DataFlow-KPS-2026**
   (`dataflow/statics/pipelines/api_pipelines/core_speech_benchmark_pipeline.py`
   inside the `dataflow` package). Install that package and make sure it imports.

> The script only calls an already-deployed ASR service; it **never loads a model itself**.
> The model name must match what the server actually serves.

### Mode 1: local package, single recording

```bash
python run_hf_benchmark.py \
  --local-package-root /path/to/benchmark_unified \
  --dataset aishell1 --limit 1 \
  --output-dir ./benchmark_runs/local_aishell1_one \
  --run-label aishell1-local-one
```

### Mode 2: local package, full AISHELL1

Omit `--limit` to process every recording in the dataset.

```bash
python run_hf_benchmark.py \
  --local-package-root /path/to/benchmark_unified \
  --dataset aishell1 \
  --output-dir ./benchmark_runs/local_aishell1_full \
  --run-label aishell1-local-full
```

### Mode 3: Hugging Face, single recording

```bash
python run_hf_benchmark.py \
  --repo-id CoreSpeech/speech_bench \
  --dataset aishell1 --limit 1 \
  --output-dir ./benchmark_runs/hf_aishell1_one \
  --run-label aishell1-hf-one
```

### Mode 4: Hugging Face, all 11 datasets

```bash
run_id=$(date +%Y%m%d_%H%M%S)
for dataset in aishell1 aishell4 alimeeting_near ami_official_test childmandarin_test \
               kespeech_dialect kespeech_mandarin librispeech_test-clean \
               librispeech_test-other magicdata_ramc seniortalk_test; do
  python run_hf_benchmark.py \
    --repo-id CoreSpeech/speech_bench \
    --dataset "$dataset" \
    --output-dir "./benchmark_runs/hf_${run_id}_${dataset}" \
    --run-label "Qwen3-ASR-${dataset}" || break
done
```

> **Note**: even with `--limit 1`, HF mode downloads the complete TAR for that dataset and
> extracts only the selected recordings. Full audio archives total roughly 6.4 GB.

### Output

Each run produces its own directory (which must not already exist — the script never
overwrites previous results):

| File | Content |
|---|---|
| `cer_summary.json` | Headline metrics: dataset, split, model, protocol, language, revision, per-variant S/D/I counts and rates |
| `cer_per_recording.jsonl` | Detailed per-recording scores |
| `inputs/benchmark.jsonl` | Exact pipeline input (auditable row by row) |
| `audio_root/` | Extracted audio |
| pipeline output dir | Per-node intermediate artifacts; path recorded in `cer_summary.json` |

`cer_summary.json` records `resolved_revision` (the actual HF commit SHA), so every run
can be traced back to a specific data version.

---

## Verifying results

To check the numbers without re-running recognition:

```bash
python - <<'PY'
import json
s = json.load(open("benchmark_runs/<run>/cer_summary.json"))
for variant in ("basic", "normalized"):
    cer = s["metrics"][variant]["cer"]
    print(variant, f"CER={cer['rate']*100:.4f}%",
          f"({cer['errors']}/{cer['reference_units']})")
PY
```

Per-recording audit: every row in `cer_per_recording.jsonl` carries `substitutions`,
`deletions`, `insertions`, `errors` and `reference_units`, so the totals can be
recomputed directly in pandas or a spreadsheet.

---

## Delivery manifest

| Asset | Repository | Revision | Content |
|---|---|---|---|
| Core speech corpus (1) | `CoreSpeech/Speech_dataset` | `01d4f10487f00d2df833e5145049586514383209` | 82.4720 hours, authorized delivery |
| Core speech corpus (2) | `CoreSpeech/Speech_dataset_2` | `245d8250e78499c7a36d5acad33d795811cee831` | 934.5076 hours, authorized access |
| Speech benchmark | `CoreSpeech/speech_bench` | `5228fec36dea8bd7dd89779ad0d7de139d5e6650` | 44.9224 hours |

The core corpora total **1,016.9797 hours** from 12 public sources:
Emilia, KeSpeech, ChildMandarin, DuplexConv, MagicData-RAMC, SeniorTalk, AliMeeting,
AISHELL-4, LibriSpeech, GLOBE, AMI, ICSI.

Language mix: Chinese 778.96 h (76.60%), English 238.02 h (23.40%).
Scene mix: monologue 708.81 h (69.70%), dialogue 125.07 h (12.30%), meeting 183.10 h (18.00%).

> Duration is aggregated over `selected_seconds` and a unique session timeline:
> reprocessed records, split segments, and multiple channels of the same session
> are not counted twice.

---

## Limitations

- **Corpus and benchmark are not in this repository.** They are licensed data and must be
  fetched from Hugging Face at the revisions above; they cannot be redistributed with the code.
- **The model is an external service.** `Qwen3-ASR-1.7B` is called over HTTP and is not
  bundled, so reproducing results requires your own ASR service.
- **The model name is a label, not a probe.** `--model-name` is sent in the request; the
  script does not verify which model the server actually loaded. The `model_name` recorded in
  `cer_summary.json` is the **declared** value.
- **Dialect coverage.** The core corpus includes 50.0086 hours of KeSpeech covering 8 Mandarin
  sub-dialects. The dialect subset CER in the benchmark is 1.1271% over a small sample and is
  auxiliary only.
- **Reproduction drift.** If the ASR service changes model version or decoding parameters,
  results will move. Archived results correspond to the service state at delivery time and are
  kept fixed as evidence.
