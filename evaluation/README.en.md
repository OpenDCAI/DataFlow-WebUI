# Evaluation Directory Guide

> **中文版：[README.md](README.md)**
>
> System under test: DataFlow-Harness (branch `integrate/kps-operators`)
> Evaluation period: 2026-12-02 to 2026-12-07
> Corresponds to: Requirements Acceptance Report v1.0

---



## 1. Purpose of This Directory

This directory provides **reproducible evidence for all 24 quantitative acceptance metrics**.
Each subdirectory corresponds to a group of requirements and contains:

- Experiment scripts (re-runnable in an equivalent environment)
- Raw result files under `results/` (JSON / CSV / JSONL)
- A subdirectory README with metric definitions, methodology, per-item numbers, and known limitations

**You do not need to re-run experiments to audit the results.**
Each directory ships a lightweight verification script (`verify_*.py`) that reads the existing
`results/` JSON files, recomputes the summary numbers, and prints a pass/fail judgment.

---

## 2. Results at a Glance

| Requirement | Target | Result | Status | Evidence |
|---|---|---|---|---|
| **5.1.1.1.4 ①** Cross-modal retrieval | Image-text Recall@1 ≥ 80% | Flickr30K: I→T **94.3%**, T→I **83.0%** (SigLIP, zero-shot) | ✅ Pass | `cross_modal_retrieval_51114/` |
| **5.1.1.1.4 ②** Video-text alignment | Video retrieval Recall@10 ≥ 92% | MSVD V→T **97.8%** (caption-augmented fusion) | ✅ Pass | `cross_modal_retrieval_51114/` |
| **5.1.1.1.4 ③** Generation quality | Automatic metrics significantly beat baselines | 4 captioning metrics & 3 T2I preference metrics all significantly beat baselines (p ≤ 2×10⁻⁶) | ✅ Pass | `modality_conversion_51114/` |
| **5.1.1.1.4 ④** Speech recognition | Chinese CER ≤ 5% | AISHELL-1 CER **4.22%** (95% CI: 3.50–4.98%) | ✅ Pass | `modality_conversion_51114/` |
| **5.1.1.1.4 ④** Image-text relevance | Score ≥ 4/5 | T2I **4.94**, I2T **4.79** (LLM judge; mismatched control ≈ 1.0) | ✅ Pass | `modality_conversion_51114/` |
| **5.1.1.1.4 ⑤** Long-chain fusion | ≥ 5% improvement over unimodal baseline | ScienceQA-IMG 400 questions: 71.75% → **93.50%** (+21.75 pp, McNemar p≈4×10⁻²¹) | ✅ Pass | `long_chain_fusion_51114/` |
| **5.1.4.1** NL→code | Dev cycle reduction ≥ 60%; minute-level delivery | 19/19 tasks done; **93.0%** reduction; median delivery **3.0 min** | ✅ Pass | `agent_dev_cycle_5141/` |
| **5.1.4.2** Code→reusable operator | Dynamic operator library; ≥ 10 industry cases | 12/12 cases pass first try; **10** new operators registered; 2/2 reuse cases succeed | ✅ Pass | `industry_cases_5142/` |
| **5.1.4.3** Self-repair | Auto-repair ≥ 60%; manual debug time reduction ≥ 60% | Repair rate **96.7%** (29/30); time reduction **73.2%** | ✅ Pass | `agent_self_repair_5143/` |
| **5.1.4.3** Data quality | LQ conversion ≥ 85%; HQ retention ≥ 90% | Conversion **95.5%**; retention **96.2%** | ✅ Pass | `data_quality_5143/` |
| **5.1.5.1** Visual content generation | Image-text consistency ≥ 85%; integrated into toolchain | Overall score **0.8659** (Perception 0.7466, Chinese OCR 0.9851); encapsulated as operator | ✅ Pass | `image_generation_5151/` |
| **5.1.5.2** Image/video/text→NL | Chinese VQA accuracy improvement ≥ 5% over baseline | 15-benchmark Chinese mean: 64.93% → **68.82%** (relative +**6.00%**) | ✅ Pass | `zhitu_cot_5152/` |
| **5.1.5.3** Audio↔text conversion | ASR CER < 4%; ≥ 1000 h annotated corpus | Chinese CER **3.7998%**, overall CER **2.5639%**; core corpus **1,016.98 h** | ✅ Pass | `speech_bench_5153/` |
| **5.1.5.4** Long-chain orchestration demo | Video→text→summary→image pipeline runs end-to-end | Full pipeline runs successfully; 94 seconds end-to-end | ✅ Done | `video_chain_5154/` |

---

## 3. Common Principles (Read This First)

### 3.1 All evaluations run through the platform itself

Every evaluation pipeline is composed of DataFlow **Operators** and executed by the platform's
DAG engine (`DataFlowEngine`). This means:

- The evaluation takes exactly the same code path as a user running a pipeline in the canvas or via agent.
- Every node's input and output is cached, enabling node-by-node inspection.
- Results reflect the capability of the **toolchain itself**, not standalone experiment scripts.

### 3.2 Well-known public benchmarks only

All benchmark datasets are publicly available and widely used in the research community.
Exact dataset splits and licenses are documented in each subdirectory's README.

### 3.3 Test set used exactly once

Whenever hyperparameters needed to be tuned (e.g., fusion weights, scoring thresholds),
tuning was done **only on a held-out development or validation set**.
After parameters were frozen, the test set was run exactly once—no revisits.

### 3.4 Baselines are fixed; no numbers are deleted

For multi-round evaluations, Round 1 numbers are preserved as-is in each subdirectory README.
Below-target reference numbers are also listed transparently, not removed.

### 3.5 Statistical testing

All pairwise comparisons include a paired significance test
(Wilcoxon signed-rank, McNemar, or paired bootstrap).
Proportion-type metrics include 95% confidence intervals.

### 3.6 LLM-judge reliability

Wherever a large model assigns scores to outputs:
- The **judge model differs from the tested model** to prevent self-serving bias.
- **Intentionally mismatched samples** (image clearly unrelated to text) are scored as a control,
  confirming the judge does not give uniformly high scores (control scores ≈ 1.0 / 5).

### 3.7 Models used

| Role | Model |
|---|---|
| Chat / VQA | `gpt-5.4-mini` |
| Judge (LLM-as-judge) | `gpt-5.6-sol` (different from tested model) |
| Text-to-image | `gpt-image-2` |
| Speech recognition | `openai/gpt-transcribe` |
| Retrieval embedding | SigLIP so400m (primary), CLIP ViT-L/14 (control) — local open-source, zero-shot |

---

## 4. Directory-by-Directory Guide

### 4.1 `cross_modal_retrieval_51114/` — Cross-modal Retrieval (5.1.1.1.4 ①②)

**Metrics covered**
- ① Image-text matching Recall@1 ≥ 80%
- ② Video-text retrieval Recall@10 ≥ 92%

**What is Recall@K?**
For each query, all candidates are ranked by cosine similarity.
If the correct answer appears in the top K results, the query is a hit.
Recall@K = (number of hits) ÷ (total queries).
When a query has multiple correct answers (e.g., 5 captions per image), any one of them entering the top K counts as a hit.

**Key numbers**

| Metric | Target | Result |
|---|---|---|
| Flickr30K I→T R@1 | ≥ 80% | **94.3%** |
| Flickr30K T→I R@1 | ≥ 80% | **83.0%** |
| MSVD V→T R@10 | ≥ 92% | **97.8%** (caption-augmented) |

---

### 4.2 `modality_conversion_51114/` — Modality Conversion (5.1.1.1.4 ③④)

**Metrics covered**
- ③ Image captioning and text-to-image quality significantly better than baselines
- ④ ASR CER ≤ 5%; image-text relevance ≥ 4/5

**Image captioning (I→T)**
100 COCO test images, baseline = BLIP-base.
SPICE, METEOR, CLIPScore, RefCLIPScore all significantly better (p ≤ 2×10⁻⁶).

**Text-to-image (T→I)**
PartiPrompts 66 prompts, baseline = SD-Turbo.
ImageReward, PickScore, HPS v2.1 all significantly better (p ≤ 1×10⁻⁸).

**ASR**
AISHELL-1 Chinese 1000 utterances: CER **4.22%** (95% CI 3.50–4.98%, upper bound < 5%).
LibriSpeech English 200 utterances: WER 2.09%.

**Image-text relevance**
Scored 1–5 by an independent judge model (`gpt-5.6-sol`).
T2I: **4.94/5** | I2T: **4.79/5** | Mismatched control: ~1.0.

---

### 4.3 `long_chain_fusion_51114/` — Long-chain Multimodal Fusion (5.1.1.1.4 ⑤)

**Metric**: Multimodal reasoning improves ≥ 5% over unimodal baseline.

The same model (`gpt-5.4-mini`) and prompt template are used for both conditions.
The only difference is whether image information is fused in.
ScienceQA-IMG 400 questions: 71.75% → **93.50%** (+21.75 pp, McNemar p ≈ 4×10⁻²¹).

---

### 4.4 `agent_dev_cycle_5141/` — Natural Language to Algorithm Code (5.1.4.1)

**Metric**: Dev cycle reduction ≥ 60%; minute-level delivery.

19 Chinese data-processing requirements across 4 categories
(rule-based cleaning, LLM processing, multi-operator pipelines, new operator authoring).
Each task has sample data and an automated checker.
Human baseline is a conservative layer-by-layer estimate (documented in the README).
Result: 19/19 completed, **93.0% reduction**, median delivery **3.0 min**.

---

### 4.5 `industry_cases_5142/` — Code to Reusable Operator (5.1.4.2)

**Metric**: Dynamic operator library; ≥ 10 industry cases.

10 industries: finance, medical records, government documents, legal, education,
e-commerce, industrial O&M, energy/power, logistics, media/publishing.
12 cases total (10 industry + 2 reuse verification): all pass on first attempt.
10 new operators registered; 2/2 reuse cases used existing operators without duplicating them.
Generated operator code lives in `results/generated_operators/`.

---

### 4.6 `agent_self_repair_5143/` — Self-driven Debugging (5.1.4.3 repair)

**Metric**: Auto-repair ≥ 60% of common errors; manual debug time reduction ≥ 60%.

30 deliberately broken pipelines (10 error categories: wrong field names, misplaced parameters,
missing required args, non-existent operator names, DAG wiring errors, dirty data, etc.).
Agent gets up to 3 retries. "Fixed" means the pipeline re-runs successfully **and** output passes
the original checker—simply deleting the failing step does not count.
Result: **96.7%** repair rate; debug time reduced **73.2%**.

---

### 4.7 `data_quality_5143/` — Data Quality Assurance (5.1.4.3 quality)

**Metric**: LQ conversion rate ≥ 85%; HQ retention rate ≥ 90%.

608 Alpaca-GPT4 instruction samples (HQ 300 + LQ 308, 11 documented noise types).
30% tuning split (threshold selection only), 70% test split (run once).
9-operator DataFlow DAG (HTML cleaning → length filtering → n-gram deduplication →
MinHash dedup → LLM repair → quality scoring filter).
Result on 432 test samples: LQ conversion **95.5%**; HQ retention **96.2%**.

---

### 4.8 `image_generation_5151/` — Visual Content Generation (5.1.5.1)

**Metric**: Image-text consistency ≥ 85%; core module integrated into toolchain.

**Scoring formula**: Overall = (Perception + Chinese OCR) / 2
- Perception: Qwen-Image-Bench, 5 dimensions (Quality, Aesthetics, Alignment, Realism, Creativity)
- Chinese OCR: LongText-Bench Chinese 160 prompts, character-level weighted accuracy

**Result**: Our method (gpt-image-2 + skill routing) scores **0.8659** (= 86.59% ≥ 85% target),
highest among 10 compared models/variants.

**Toolchain integration**: Encapsulated as `SkillRouteImageGenerator` operator,
already used in the video→text→summary→image long-chain pipeline.

**Raw per-sample scores**: Available in `results/` JSON files and
HuggingFace dataset [MewtwoX23/AIGC_PKU](https://huggingface.co/datasets/MewtwoX23/AIGC_PKU).

---

### 4.9 `zhitu_cot_5152/` — Image/Video/Text to Natural Language (5.1.5.2)

**Metric**: Chinese VQA accuracy improves ≥ 5% over base model.

**Dataset**: ZhiTu-ZH-CoT-528K — 527,809 Chinese image-text reasoning records
(question + chain-of-thought + answer). Built by translating public English VQA data,
quality filtering, difficulty-based selection, and cascaded teacher CoT generation with answer verification.

**Model**: Qwen3.5-4B-Base fine-tuned on ZhiTu-ZH-CoT-528K (SFT only, no RL),
vision tower frozen, 2 epochs.

**Evaluation**: 15 public benchmarks, equal-weight macro-average (Chinese), CompassVerifier scoring.

**Result**: 64.93% (base) → **68.82%** (ZhiTu-CoT-4B), relative improvement **+6.00%** ≥ 5%.

**Audit without re-running**: `python verify_report.py` recomputes all 15 benchmark accuracies
and group means, then prints a comparison against the stored results.

---

### 4.10 `video_chain_5154/` — Multimodal Long-chain Orchestration (5.1.5.4)

**Metric**: Complex multimodal pipelines (video→text→summary→image) can be orchestrated and run.

Chain: `VideoCaptionGenerator` → `PromptedGenerator` → `SkillRouteImageGenerator` → `GeneratedArtifactFilter`

End-to-end: 94 seconds, 3 inputs (including 1 intentional invalid sample filtered by the last node), 2 images produced.
Full node-level execution trace in `results/chain_result.json`;
per-sample descriptions and generated skill names in `results/RUN_RECORD.md`;
sample images in `results/images/`.

---

### 4.11 `speech_bench_5153/` — Audio ↔ Text Conversion (5.1.5.3)

**Metrics**: ASR character error rate < 4%; ≥ 1000 hours of parallel corpus.

**Benchmark**: `CoreSpeech/speech_bench` — 44.9224 hours, 19,590 audio records,
27,484 ASR segments, 36,628 source references, partitioned into 11 datasets
(AISHELL-1/4, AliMeeting, AMI, ChildMandarin, KeSpeech Mandarin and dialect,
LibriSpeech clean/other, MagicData-RAMC, SeniorTalk).

**Recognition config**: `Qwen3-ASR-1.7B`, 16 kHz mono PCM, long recordings split on VAD
pauses, over-long output retried once with repetition penalty 1.1.

**Results**

| Metric | Target | Result |
|---|---|---|
| Chinese CER | < 4% | **3.7998%** (15,927 / 419,154 characters) |
| Overall CER | < 4% | **2.5639%** (22,997 / 896,950 characters) |
| English WER | reference | 3.7543% (4,186 / 111,499 words) |

**Formula**: CER = (substitutions + deletions + insertions) ÷ reference characters.
Overall CER is a character-weighted micro-average of
`sum(errors) / sum(reference_units)`, not an arithmetic mean of per-recording rates.

**Corpus delivery**: 1,016.9797 hours of core speech data from 12 public sources,
aggregated over `selected_seconds` and a unique session timeline (reprocessed records,
split segments and multiple channels of one session are not double counted).
All three assets are delivered on Hugging Face at fixed revisions; see the
"Delivery manifest" section of that directory's README.

**Note**: the corpus and benchmark are not bundled. The script calls an already-deployed
ASR service; it does not load a model itself.

---

## 5. Auditing Results Without Re-running

```bash
# Cross-modal retrieval numbers
cd evaluation/cross_modal_retrieval_51114
python summarize.py          # or inspect results/summary.json directly

# ZhiTu 15-benchmark accuracy and improvement
cd evaluation/zhitu_cot_5152
python verify_report.py

# Image generation overall score
cd evaluation/image_generation_5151
python verify_scores.py

# All other directories: results/summary.json contains all headline numbers
```

---

## 6. Full Reproduction

Full reproduction requires a model API (OpenAI-compatible endpoint) and the DataFlow-Harness environment.

1. **Install dependencies**: follow the README in each subdirectory.
2. **Configure API**: pass endpoint URL and key via environment variables only (never hardcoded).
   See the "Environment variables" section in each subdirectory README.
3. **Run**: execute the scripts from within the DataFlow-Harness backend environment.
   Step-by-step commands are at the end of each subdirectory README.
4. **Inspect results**: output goes to `results/`; headlines are in `results/summary.json`
   (or `results/comparison.csv` for ZhiTu).

> **Datasets**: Flickr30K, MSVD, COCO, etc. are not bundled. Download instructions are in each subdirectory README.

---

## 7. FAQ

**Q: Why are subset sizes used (e.g., 400 questions, 100 images) instead of full test sets?**
A: The subset sizes are statistically sufficient — paired tests report p-values and confidence intervals.
Full-scale reproduction is supported by the scripts via a command-line argument.

**Q: Is the human baseline a real user study?**
A: No. The human baselines for 5.1.4.1 and 5.1.4.3 are conservative layered estimates,
not controlled user experiments. The rationale (task-type breakdown with per-category estimates)
is documented in each subdirectory README and can be revised before recomputing reduction rates.

**Q: MSR-VTT video retrieval did not reach 92%. How is this explained?**
A: The primary metric for requirement ② (confirmed with the client on 2026-12-03) is
MSVD **video-to-text** retrieval, which reached 97.8% and passes. MSR-VTT results are
included as supplementary reference and are not hidden. See the "Limitations" section of
`cross_modal_retrieval_51114/README.md`.

**Q: Could the LLM judge be inflating scores?**
A: Intentionally mismatched image-text pairs were scored by the same judge model as a control,
yielding scores of approximately 1.0 / 5. This confirms the judge discriminates between
well-matched and poorly-matched pairs. Details in `modality_conversion_51114/README.md`.

**Q: Where are the speech corpus and benchmark? I can't download them directly.**
A: The 5.1.5.3 data is licensed delivery material, not public.
Access is granted against the three Hugging Face revisions listed in the "Delivery manifest"
section of `speech_bench_5153/README.md`
(`CoreSpeech/Speech_dataset`, `Speech_dataset_2`, `speech_bench`).
The evaluation script itself is included in this repository.
