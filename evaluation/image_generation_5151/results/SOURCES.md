# 结果文件来源

本目录只放汇总层级的小文件（合计 28 KB）。逐样本产物（判分、OCR 原始输出、生成图片）体积大，
保留在公开数据集 [MewtwoX23/AIGC_PKU](https://huggingface.co/datasets/MewtwoX23/AIGC_PKU)。

| 本目录文件 | 数据集路径 | 内容 |
|---|---|---|
| `image_report.csv` | `images/report_scores.csv` | 9 个方法的感知分、中文 OCR、综合分 |
| `qwen_image_bench_gems_scores.json` | `images/qwen-image-bench/gems/scores.json` | 五个一级维度及二级、三级得分（998 张） |
| `qwen_image_bench_scope_scores.json` | `images/qwen-image-bench/scope/scores.json` | 同上（1000 张） |
| `longtext_bench_gems_scores.json` | `images/longtext-bench/gems/scores.json` | OCR 汇总（292 张） |
| `longtext_bench_scope_scores.json` | `images/longtext-bench/scope/scores.json` | OCR 汇总（160 张） |
| `longtext_bench_gpt_image_2_scores.json` | `images/longtext-bench/gpt-image-2/scores.json` | OCR 汇总（160 张） |
| `release_counts.json` | `release_counts.json` | 数据集各目录的样本数 |

## 未放进本目录的内容

| 数据集路径 | 体积 | 内容 |
|---|---:|---|
| `images/qwen-image-bench/{gems,scope}/judged.jsonl` | 5.9 MB × 2 | 逐题判分 |
| `images/qwen-image-bench/{gems,scope}/manifest.jsonl` | 0.39 MB × 2 | 生成清单 |
| `images/longtext-bench/{gems,scope,gpt-image-2}/ocr.jsonl` | 0.15–0.36 MB | 逐图 OCR 结果 |
| `media/images/...` | 约 6.4 GB | 生成图片与视频 |
| `video/` | 0.8 MB | 视频提示词、分数、分类汇总 |

## 外部依赖

| 用途 | 来源 | 备注 |
|---|---|---|
| 评测提示词与元数据 | `Qwen/Qwen-Image-Bench`（`qwen_image_bench_hf_v0518.jsonl`） | 公开 |
| 27B 判分模型 | `Qwen/Qwen-Image-Bench` 权重 | 公开，需 GPU |
| LongText-Bench 提示词 | 见 `upstream/THIRD_PARTY_NOTICES.md` | 已随包提供 |
| 被测生成模型 | gpt-image-2（OpenAI 兼容接口）、GEMS、SCOPE | 接口与框架均由包内代码调用 |

输入与权重全部公开可获取，`upstream/evaluation/README.md` 给出完整的生成与打分命令。
