# AIGC PKU

AIGC PKU studies prompt enhancement for image and video generation. It provides four single-shot generation frameworks, scripts for three benchmarks, and the outputs used to reproduce the reported measurements.

- [Generated images, videos, prompts, and scores on Hugging Face](https://huggingface.co/datasets/MewtwoX23/AIGC_PKU)
- [End-to-end evaluation guide](evaluation/README.md)
- [Reported image scores](results/image_report.csv)

## Frameworks

| Code | Modality | Generation workflow |
| --- | --- | --- |
| [GEMS_Image](frameworks/GEMS_Image) | Image | Select an optional task skill, rewrite the prompt when applicable, generate one image. |
| [SCOPE_Image](frameworks/SCOPE_Image) | Image | Decompose constraints, reason when needed, synthesize a prompt, generate one image. |
| [GEMS_Video](frameworks/GEMS_Video) | Video | Route to a video skill, extract requirements, write a director prompt, generate with Seedance. |
| [SCOPE_Video](frameworks/SCOPE_Video) | Video | Decompose temporal constraints, resolve semantic gaps when needed, synthesize a prompt, generate with Seedance. |

GEMS uses a language-model API and checked-in skill instructions. SCOPE runs the checked-in skills through the Codex CLI and saves case-level stages. The image frameworks use an OpenAI-compatible image endpoint. Both video frameworks use a Seedance-compatible task endpoint with submit, poll, and download operations.

## Set up

Python 3.10 or 3.11 is recommended. Commands below run from the repository root on Linux or macOS. Use a Linux GPU environment for the benchmark scorers.

```bash
git clone https://github.com/zengkaiya/AIGC_PKU.git
cd AIGC_PKU
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -U pip
python -m pip install -r requirements.txt -e frameworks/SCOPE_Image -e frameworks/SCOPE_Video
cp configs/.env.example .env
```

Fill the variables for the methods you want to run. Keep the file local. Load it into the current shell before running any entry point.

```bash
set -a
. ./.env
set +a
```

| Operation | Variables |
| --- | --- |
| GEMS image generation | `GEMS_IMAGE_BASE_URL`, `GEMS_IMAGE_API_KEY`, `GEMS_IMAGE_MODEL` |
| GEMS prompt enhancement | `GEMS_MLLM_BASE_URL`, `GEMS_MLLM_API_KEY`, `GEMS_MLLM_MODEL` |
| SCOPE image generation | `SCOPE_IMAGE_BASE_URL`, `SCOPE_IMAGE_API_KEY`, `SCOPE_IMAGE_MODEL`, optional `SCOPE_IMAGE_SIZE` |
| GEMS video generation | `GEMS_VIDEO_API_BASE`, `GEMS_VIDEO_API_KEY`, optional `GEMS_VIDEO_MODEL` |
| SCOPE video generation | `SCOPE_VIDEO_BASE_URL`, `SCOPE_VIDEO_API_KEY`, optional `SCOPE_VIDEO_MODEL` |
| Seedance baseline | `SEEDANCE_API_BASE`, `SEEDANCE_API_KEY`, optional `SEEDANCE_MODEL` |

The OpenAI-compatible URLs in the template include the API version path, usually `/v1`. Video URLs are endpoint roots, since the clients append `/v1/video/generations`. Use matching model versions and output settings across a baseline and its enhanced methods.

For SCOPE, install and sign in to the [Codex CLI](https://developers.openai.com/codex/cli/). Set `SCOPE_CODEX_MODEL` to an available model. Leave `SCOPE_CODEX_PROVIDER` empty to use your CLI's configured provider, or set it to the name of a provider already configured in the CLI. The CLI must be able to read framework skills, write the requested case directory, and call the configured generation endpoint.

## Generate a sample

```bash
python frameworks/GEMS_Image/infer.py --prompt '一只猫坐在窗台上'
python frameworks/SCOPE_Image/infer.py --prompt '横幅上只写 12×4 的结果' --run-id smoke
python evaluation/video/gems_video.py --limit 1 --workers 1 --run-name gems_smoke
python evaluation/video/scope_video.py --limit 1 --workers 1 --run-name scope_smoke
```

Each video runner accepts `--input` with JSONL rows containing `id`, `prompt`, and `category`. The evaluation guide shows how to rerun all three systems on the same 200 prompts. These smoke commands call the configured generation services.

## Reproduce the reported video scores

No model credentials, GPU, or media downloads are required to aggregate the released scores.

```bash
python -m pip install huggingface_hub
hf download MewtwoX23/AIGC_PKU video/prompts.jsonl video/scores.jsonl \
  --repo-type dataset --local-dir outputs/release
python evaluation/report_scores.py video \
  --prompts outputs/release/video/prompts.jsonl --scores outputs/release/video/scores.jsonl
```

| Method | Shared prompts | Four-metric score |
| --- | ---: | ---: |
| Seedance | 200 | 0.8471 |
| GEMS_Video | 200 | 0.8735 |
| SCOPE_Video | 200 | 0.8636 |

The four equally weighted metrics are subject consistency, background consistency, motion smoothness, and imaging quality. The script validates prompt IDs and gives each video equal weight in the overall average. It also emits means by prompt category.

The [image results table](results/image_report.csv) reports gpt-image-2 at **0.8445**, gpt-image-2 + GEMS at **0.8559**, and gpt-image-2 + SCOPE at **0.8629**. The dataset card documents which image runs have sample-level artifacts and their coverage. API output can vary across runs, so re-aggregation of stored scores and fresh generation answer different reproduction questions.

## Repository layout

```text
frameworks/       Agents, skills, and generation clients
evaluation/
  data/           Shared video and LongText-Bench prompts
  image/          GEMS, SCOPE, and raw-prompt image benchmark runners
  video/          Seedance, GEMS, and SCOPE video benchmark runners
  qwen_image_bench/    Q-Judger inference and scoring
  longtext/       OCR inference and character-match scoring
  scivbench/      Sci-VBench visual metric implementation
  report_scores.py    Report aggregation
configs/         Environment variable template
results/         Reported aggregates
```

The [third-party notices](THIRD_PARTY_NOTICES.md) identify benchmark and framework sources.
