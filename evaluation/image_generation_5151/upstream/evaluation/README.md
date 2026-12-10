# Evaluation and reproduction

Run commands from the repository root after [configuring generation](../README.md#set-up). Use separate virtual environments for the judge models and Sci-VBench. Their PyTorch, Transformers, and CUDA dependencies can differ. Model weights are installed separately.

## Video generation

The default input is [the 200-prompt set](data/video_prompts_200.jsonl) across 18 VBench-2.0 categories. The baseline passes the source prompt to Seedance. GEMS and SCOPE pass their enhanced prompt. For the study, every method targets Seedance 2.5, 480p, five seconds, 16:9, audio off, and watermark off.

```bash
python evaluation/video/seedance.py --workers 4
python evaluation/video/gems_video.py --workers 4
python evaluation/video/scope_video.py --workers 4
```

Each method produces `outputs/vbench/<method>/<id>.mp4`. The assisted methods also write JSONL metadata, and SCOPE stores individual case artifacts under `frameworks/SCOPE_Video/runs/` by default. Use `--limit 1` and distinct run names when checking credentials. Existing outputs are reused, so use a new run directory when changing a generation configuration. A completed subset can be extended with the same configuration.

## Video scoring

Use Python 3.10 or 3.11 with a compatible GPU build of PyTorch and TorchVision. Sci-VBench score extraction uses Decord and the metric checkpoints listed in its upstream documentation. Install from the bundled revision and fetch the assets listed by the weight checker.

```bash
python -m pip install -e 'evaluation/scivbench[vt]'
python -m scivbench_eval.vt.weights --weights-dir models/vbench --commands
python -m scivbench_eval.vt.weights --weights-dir models/vbench --check
python -m scivbench_eval.vt.run_vt \
  --video_dir outputs/vbench --output_dir outputs/video_scores \
  --models seedance,gems_video,scope_video --weights-dir models/vbench \
  --metrics subject_consistency,background_consistency,motion_smoothness,imaging_quality \
  --device cuda --batch-size 32
python evaluation/report_scores.py video \
  --prompts evaluation/data/video_prompts_200.jsonl --score-root outputs/video_scores
```

The weight checker prints commands for the upstream metric suite. Follow [the component-specific weight list](scivbench/docs/VT_WEIGHTS.md) when preparing those assets. Lower `--batch-size` if GPU memory is limited. The aggregating script checks all supplied models have the same complete prompt ID set. For partial experiments, supply a prompt manifest containing the same subset.

To rescore the original videos, [download and unpack the release](https://huggingface.co/datasets/MewtwoX23/AIGC_PKU#accessing-media). Point `--video_dir` at the extracted `aigc-pku-data/video` directory. To recompute aggregates from released scores without video inference, use the [README command](../README.md#reproduce-the-reported-video-scores).

## Image generation

The benchmark metadata file provides the Chinese input prompts and the rubric IDs. Download it into the folder read by the batch runners.

```bash
python -m pip install huggingface_hub
hf download Qwen/Qwen-Image-Bench qwen_image_bench_hf_v0518.jsonl \
  --repo-type dataset --local-dir evaluation/data
```

### Qwen-Image-Bench

Run one generation per available prompt. The no-skills option passes the original prompt directly to the configured image backend.

```bash
python evaluation/image/infer_qwen_image_bench.py --run-name gpt_image_2 --no_skills --workers 4
python evaluation/image/infer_qwen_image_bench.py --run-name gems_image --workers 4
python evaluation/image/scope_image.py --benchmark qwen-image-bench --run-name scope_image --workers 4
```

Each manifest is written to `outputs/qwen-image-bench/<run-name>.jsonl`, with matching PNGs under `images/<run-name>/`. Use a GPU environment sized for the 27B Q-Judger and install [its pinned Transformers version and MS-Swift requirements](qwen_image_bench/requirements.txt).

```bash
python -m pip install -r evaluation/qwen_image_bench/requirements.txt
python evaluation/qwen_image_bench/judge.py \
  --input outputs/qwen-image-bench/scope_image.jsonl \
  --model Qwen/Qwen-Image-Bench --hf-bench-repo Qwen/Qwen-Image-Bench
```

The judge writes `*_judged.jsonl`, `*_bench_scores.json`, and an Excel breakdown. `--local-metadata evaluation/data/qwen_image_bench_hf_v0518.jsonl` uses the already downloaded metadata. To aggregate a released `judged.jsonl` directly, run the same script with `--score-only --input <path-to-judged.jsonl>`. It only needs Pandas, Pillow, OpenPyXL, and tqdm in score-only mode. `qwen_image_bench/compute_scores.py` handles the upstream multi-model benchmark metadata format. `qwen_image_bench/multi_infer.sh` can dispatch independent manifests across GPUs.

### LongText-Bench Chinese

The Chinese split has 160 prompts. The public benchmark protocol uses four generation repeats per prompt. Set `--repeats` explicitly when matching a specific release.

```bash
python evaluation/image/infer_longtextbench_noagent.py --run-name gpt_image_2 --repeats 4 --workers 4
python evaluation/image/infer_longtextbench.py --run-name gems_image --repeats 4 --workers 4
python evaluation/image/scope_image.py --benchmark longtextbench --run-name scope_image --repeats 4 --workers 4
```

Generation writes PNGs with `<prompt_id>_<repeat>.png` names under `outputs/longtextbench/images/<run-name>/`. Run OCR with one GPU process per device and replace `--nproc-per-node` as needed.

```bash
python -m pip install -r evaluation/longtext/requirements.txt
mkdir -p outputs/ocr/scope_image
torchrun --standalone --nproc-per-node=1 evaluation/longtext/evaluate_text_reward.py \
  --sample_dir outputs/longtextbench/images/scope_image --output_dir outputs/ocr/scope_image --mode zh
cat outputs/ocr/scope_image/results_chunk*.jsonl > outputs/ocr/scope_image/results.jsonl
python evaluation/longtext/summary_scores.py outputs/ocr/scope_image/results.jsonl --mode zh
python evaluation/report_scores.py image \
  --qwen-scores outputs/qwen-image-bench/scope_image_bench_scores.json \
  --ocr outputs/ocr/scope_image/results.jsonl
```

The OCR summarizer uses the normalized character-count intersection over the total number of target characters. The report averages the normalized five-pillar perception score with the OCR score. Aggregation likewise works with `scores.json` plus `ocr.jsonl` from the dataset release. For example, download the `images/qwen-image-bench/scope/scores.json` and `images/longtext-bench/scope/ocr.jsonl` artifacts to reproduce the SCOPE score.

The [released comparison CSV](../results/image_report.csv) records the report values. Available image assets include the 998-image GEMS and 1,000-image SCOPE perceptual runs, the corresponding OCR runs and the raw gpt-image-2 OCR run. The sample-level GEMS files reproduce the report row: perception 0.7267, OCR 0.9851, and overall 0.8559. The dataset card lists references for published baseline media and records cases where only aggregate results are available.

## Optional tools

- `optional/geneval2_generate.py` generates images from a user-provided GenEval2 JSONL with a `prompt` per row. Run with `--input`, `--name`, and the desired `--workers`.
- `../frameworks/GEMS_Image/server/` contains optional local image and language inference server launchers. The image servers use PyTorch, Diffusers, FastAPI, Uvicorn, and a CUDA device. Set `IMAGE_MODEL_PATH`, `IMAGE_NUM_GPUS`, and `IMAGE_PORT` as needed. GEMS can call the local HTTP `/generate` endpoint by setting `GEMS_IMAGE_BASE_URL` to the full local URL, such as `http://127.0.0.1:8000/generate`.
