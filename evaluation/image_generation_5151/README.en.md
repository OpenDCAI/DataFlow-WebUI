# 5.1.5.1 Natural language to visual content: image generation quality

This directory covers the generation-quality half of requirement **5.1.5.1**, and holds:

- `upstream/`: the complete evaluation code for image generation quality (Qwen-Image-Bench perception scoring, LongText-Bench Chinese OCR, score aggregation) plus four runnable generation frameworks.
- `upstream/results/image_report.csv`: per-metric and overall results for every method.

Model weights and generated images are not stored here. Generated images, per-sample scores and score
files are released on the [AIGC_PKU](https://huggingface.co/datasets/MewtwoX23/AIGC_PKU) dataset.

## Results

| Method | Perception | Chinese OCR | Overall |
|---|---:|---:|---:|
| gpt-image-2 (base) | 0.7069 | 0.9820 | 0.8445 |
| **gpt-image-2 + skill routing (this project)** | **0.7267** | **0.9851** | **0.8559** |
| gpt-image-2 + decomposition (SCOPE) | 0.7419 | 0.9839 | 0.8629 |
| Seedream-5.0 | 0.6846 | 0.9881 | 0.8364 |
| Seedream-4.5 | 0.6704 | 0.9873 | 0.8289 |
| Qwen-Image-3.0-pro | 0.6893 | 0.9713 | 0.8303 |
| Qwen-Image-2512 | 0.6227 | 0.9647 | 0.7937 |
| nano-banana-2.0 | 0.7089 | 0.9491 | 0.8290 |
| nano-banana-pro | 0.6976 | 0.9490 | 0.8233 |

This project uses gpt-image-2 with skill routing: overall **0.8559**, 0.0114 above the base model
(0.8445) and 0.0195 above the best public model in the table (Seedream-5.0, 0.8364).

## Scoring

All three numbers come from `upstream/evaluation/report_scores.py image`:

- **Perception**: the five level-1 dimensions of Qwen-Image-Bench — Quality, Aesthetics, Alignment,
  Real-world Fidelity, Creative Generation. Level-3 checklist scores (0/1/2) map to 0/60/100 in
  `score_utils.py` and average up through level-2 to level-1; the five level-1 scores are averaged
  and divided by 100.
- **Chinese OCR**: LongText-Bench Chinese, 160 prompts with 4 generations each. `matched_characters /
  target_characters` aggregated over all samples, i.e. character-weighted rather than per-image mean.
- **Overall** = (perception + Chinese OCR) / 2.

## Layout

```text
evaluation/image_generation_5151/
├── README.md                 Chinese documentation
├── README.en.md              this file
├── verify_scores.py          recompute overall and per-dimension scores (stdlib only)
├── results/                  aggregate scores and source map (28 KB)
└── upstream/                 evaluation and generation code
    ├── evaluation/
    │   ├── image/            Qwen-Image-Bench and LongText-Bench generation entry points
    │   ├── qwen_image_bench/ Q-Judge inference and five-dimension scoring
    │   ├── longtext/         Chinese OCR inference and character-match summarisation
    │   ├── report_scores.py  perception / OCR / overall aggregation
    │   └── data/             prompt data
    ├── frameworks/           GEMS_Image, SCOPE_Image, GEMS_Video, SCOPE_Video
    └── results/image_report.csv
```

## Relation to this project’s operator

`SkillRouteImageGenerator` (`dataflow/operators/core_vision/generate/`) follows the same route as
`upstream/frameworks/GEMS_Image/`: one language-model call routes each prompt to a skill or to none,
the routed prompt is rewritten from the skill instructions, and exactly one image is generated per
prompt with no verification or retry loop. The matching row is therefore
**gpt-image-2 + skill routing = 0.8559**.

`infer_qwen_image_bench.py --no_skills` and `infer_longtextbench_noagent.py` are the base-model
runs; `infer_qwen_image_bench.py` and `infer_longtextbench.py` enable skills.

## Reproduction

Generation needs OpenAI-compatible image and language endpoints; scoring needs a GPU and the 27B
Q-Judge. Export the variables named in `upstream/configs/.env.example`; never commit them.

```bash
cd evaluation/image_generation_5151/upstream
python -m pip install -r requirements.txt

python evaluation/image/infer_qwen_image_bench.py --run-name gems_image --workers 4
python evaluation/image/infer_longtextbench.py --run-name gems_image --repeats 4 --workers 4

python evaluation/qwen_image_bench/judge.py \
  --input outputs/qwen-image-bench/gems_image.jsonl \
  --model Qwen/Qwen-Image-Bench --hf-bench-repo Qwen/Qwen-Image-Bench

torchrun --standalone --nproc-per-node=1 evaluation/longtext/evaluate_text_reward.py \
  --sample_dir outputs/longtextbench/images/gems_image --output_dir outputs/ocr/gems_image --mode zh
cat outputs/ocr/gems_image/results_chunk*.jsonl > outputs/ocr/gems_image/results.jsonl

python evaluation/report_scores.py image \
  --qwen-scores outputs/qwen-image-bench/gems_image_bench_scores.json \
  --ocr outputs/ocr/gems_image/results.jsonl
```

To check the published scores without regenerating:

```bash
python verify_scores.py            # recompute every overall score from the bundled CSV
python verify_scores.py <csv path>
```

`verify_scores.py` reads only the CSV, uses the standard library, and imports nothing from `upstream/`.

## Result files

`results/` keeps only aggregate-level files (28 KB in total); per-sample artifacts stay on the
public dataset [MewtwoX23/AIGC_PKU](https://huggingface.co/datasets/MewtwoX23/AIGC_PKU).

| File | Content |
|---|---|
| `results/image_report.csv` | perception, Chinese OCR and overall for all nine methods |
| `results/qwen_image_bench_{gems,scope}_scores.json` | five level-1 dimension scores plus level-2 and level-3 breakdown |
| `results/longtext_bench_{gems,scope,gpt_image_2}_scores.json` | OCR aggregate and sample count |
| `results/release_counts.json` | sample counts per dataset directory |
| `results/SOURCES.md` | origin of every file, and the per-sample files deliberately left on the dataset |

`verify_scores.py` checks two things: that overall equals the mean of perception and OCR, and that
perception equals the mean of the five level-1 dimensions divided by 100. Prompts, benchmark
metadata and judge weights are all public, so the full generation-and-scoring run in
`upstream/evaluation/README.md` is reproducible.

## Mapping to the acceptance report

| Report | This directory |
|---|---|
| 3.10 generation quality (10-model comparison) | `upstream/results/image_report.csv` |
| 3.10 scoring formula (perception, overall) | `upstream/evaluation/qwen_image_bench/score_utils.py`, `upstream/evaluation/report_scores.py` |
| 3.10 toolchain integration (`SkillRouteImageGenerator`) | `upstream/frameworks/GEMS_Image/` |
| 3.13 image node in the long chain | same, with the operator in `dataflow/operators/core_vision/generate/skill_route_image_generator.py` |

## Data and sources

- Generated images and per-sample scores: Hugging Face `MewtwoX23/AIGC_PKU`.
- Qwen-Image-Bench prompts and metadata: Hugging Face `Qwen/Qwen-Image-Bench`.
- LongText-Bench prompts: see `upstream/THIRD_PARTY_NOTICES.md`.
- Third-party components and licences: `upstream/THIRD_PARTY_NOTICES.md` and the LICENSE files inside
  each framework directory.
