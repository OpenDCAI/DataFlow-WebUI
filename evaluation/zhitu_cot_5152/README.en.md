# 5.1.5.2 Image/video/text to natural language: ZhiTu-CoT-4B Chinese evaluation

This directory covers the evaluation half of requirement **5.1.5.2**: the generation, judging and
aggregation code for ZhiTu-CoT-4B on 15 Chinese image-understanding benchmarks, together with the
result files of the delivered run.

## Results

| Group | Base Qwen3.5-4B-Base | ZhiTu-CoT-4B | Gain |
|---|---:|---:|---:|
| **15-benchmark equal-weight mean** | **64.93%** | **68.82%** | **+3.89 pp, +6.00% relative** |
| Real-world, 6 benchmarks | 74.57% | 77.24% | +2.68 pp, +3.59% relative |
| Analytical, 9 benchmarks | 58.50% | 63.21% | +4.70 pp, +8.04% relative |

Output efficiency: under the same 16,384-token budget, the mean output drops from 2,179.0 to
783.2 tokens and the length-limited share from 7.07% to 0.79%.

## Protocol

| Item | Definition |
|---|---|
| Data | 15 benchmarks, 22,964 rows, 16,153 source images, 100% coverage |
| Real-world 6 | OSWorld_G, CV-Bench-2D, CV-Bench-3D, MMBench V1.1, RealWorldQA, CountBenchQA |
| Analytical 9 | SFE, MMMU val, ScienceQA, MathVista mini, MathVerse mini, LogicVista, VisuLogic, ChartQA, CharXiv reasoning |
| Judging | CompassVerifier-7B with the official CV_PROMPT on 14 benchmarks; OSWorld_G scored by coordinate and geometry hit |
| Valid answers | Answers without a valid final response count as wrong and stay in the denominator |
| Aggregation | Per-benchmark accuracy first, then an equal-weight mean over 15 benchmarks; MMBench V1.1 uses row-level accuracy |
| Generation | Open thinking, max 16,384 tokens, greedy decoding, repetition penalty 1.05, seed 42 |

This package holds the two Chinese runs (base and ZhiTu); the two English runs are not included.

## Result files

| File | Content |
|---|---|
| `results/comparison.csv` | per-benchmark scores, group means, gains |
| `results/{base,zhitu}.report.json` | per-benchmark accuracy, row count, mean output tokens, length-limited share, coverage |
| `results/{base,zhitu}.{predictions,scores}.complete.json` | completeness manifests (row counts, model, sampling settings) |
| `results/evaluation_protocol.sha256` | hash of the protocol file |
| `results/MANIFEST.md` | large per-sample files left out of the repository, with sizes and SHA256 |

The per-sample artifacts (about 585 MB) are not stored here; see `results/MANIFEST.md`.

## Reproduction

```bash
cd evaluation/zhitu_cot_5152/upstream
python -m pip install -r requirements-eval.txt
python -m zhitu.data --benchmarks-only --repo liataynat/ZhiTu \
  --revision 4c4e833167ce49be2e6874b9ced8ece307c26696 --root ./bench
# download weights to models/{base,zhitu,compass} using the repositories and revisions
# recorded in upstream/metadata/evaluation_protocol.json
CUDA_VISIBLE_DEVICES=0 python run_eval.py --root ./bench \
  --base ./models/base --zhitu ./models/zhitu --judge ./models/compass --output ./outputs
```

Data and weights are public repositories; revisions are pinned in
`upstream/metadata/evaluation_protocol.json`. To check the delivered numbers only:

```bash
python verify_report.py
```

It recomputes the 15 per-benchmark accuracies and the three group means, checks the relative gain,
and prints the mean output tokens and length-limited share.

## Mapping to the acceptance report

| Report | This directory |
|---|---|
| 3.11 evaluation method (15 benchmarks, CompassVerifier, OSWorld-G) | `upstream/zhitu/score.py`, `upstream/zhitu/point_protocol.py` |
| 3.11 results (64.93% to 68.82%) | `results/comparison.csv`, `results/*.report.json` |
| 3.11 output efficiency (2,179.0 to 783.2 tokens) | `mean_output_tokens` and `length_limited_percent` in `results/*.report.json` |
