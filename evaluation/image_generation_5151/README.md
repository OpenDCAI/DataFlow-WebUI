# 5.1.5.1 自然语言生成视觉内容：图像生成质量评测

本目录对应需求 **5.1.5.1 自然语言生成视觉内容** 的生成质量部分，包含两件事：

- `upstream/`：图像生成质量的完整评测代码（Qwen-Image-Bench 感知打分、LongText-Bench 中文 OCR、结果汇总），以及四个生成框架的可运行实现。
- `upstream/results/image_report.csv`：各方法的分项与综合结果。

本目录不含模型权重和生成图片。生成图片、逐样本打分与评分文件发布在
[AIGC_PKU](https://huggingface.co/datasets/MewtwoX23/AIGC_PKU) 数据集。

## 结论

| 方法 | 感知分 | 中文 OCR | 综合分 |
|---|---:|---:|---:|
| gpt-image-2（基模） | 0.7069 | 0.9820 | 0.8445 |
| **gpt-image-2 + 技能路由（本方案）** | **0.7267** | **0.9851** | **0.8559** |
| gpt-image-2 + 分解式生成（SCOPE） | 0.7419 | 0.9839 | 0.8629 |
| Seedream-5.0 | 0.6846 | 0.9881 | 0.8364 |
| Seedream-4.5 | 0.6704 | 0.9873 | 0.8289 |
| Qwen-Image-3.0-pro | 0.6893 | 0.9713 | 0.8303 |
| Qwen-Image-2512 | 0.6227 | 0.9647 | 0.7937 |
| nano-banana-2.0 | 0.7089 | 0.9491 | 0.8290 |
| nano-banana-pro | 0.6976 | 0.9490 | 0.8233 |

本方案采用 gpt-image-2 + 技能路由，综合分 **0.8559**，比基模 gpt-image-2（0.8445）高 0.0114；
表内全部公开模型/变体的最高值为 0.8364（Seedream-5.0），本方案比之高 0.0195。

## 评分口径

三项分数都由 `upstream/evaluation/report_scores.py image` 按同一口径计算：

- **感知分**：Qwen-Image-Bench 的五个一级维度——Quality、Aesthetics、Alignment、
  Real-world Fidelity、Creative Generation。每个一级维度由三级条目按
  `score_utils.py` 的映射聚合，条目原始分 0/1/2 映射为 0/60/100 分，对有效条目取均值得到二级、
  一级得分；五个一级维度取均值后除以 100。
- **中文 OCR**：LongText-Bench 中文 160 条，每条 4 次生成。OCR 结果按
  `matched_characters / target_characters` 在全部样本上做字符级加权汇总，不是逐图平均。
- **综合分** = (感知分 + 中文 OCR) / 2。

## 目录结构

```text
evaluation/image_generation_5151/
├── README.md                 本文件
├── README.en.md              英文说明
├── verify_scores.py          复算综合分与分项得分（只需 Python 标准库）
├── results/                  汇总分数与来源说明（28 KB）
└── upstream/                 评测与生成代码
    ├── evaluation/
    │   ├── image/            Qwen-Image-Bench 与 LongText-Bench 生成入口
    │   ├── qwen_image_bench/ Q-Judge 推理与五维打分
    │   ├── longtext/         中文 OCR 推理与字符匹配汇总
    │   ├── report_scores.py  感知分 / OCR / 综合分汇总
    │   └── data/             提示词数据
    ├── frameworks/           GEMS_Image、SCOPE_Image、GEMS_Video、SCOPE_Video
    └── results/image_report.csv
```

## 生成侧与本项目算子的对应关系

本项目的 `SkillRouteImageGenerator`（`dataflow/operators/core_vision/generate/`）
与 `upstream/frameworks/GEMS_Image/` 是同一条路线：先由一个语言模型在技能清单里为 prompt
路由一个技能（或不触发），按技能指令改写 prompt，再对每条 prompt 生成一张图，不做验证与重试。
因此本方案的分数对应上表中的 **gpt-image-2 + 技能路由 = 0.8559** 一行。

`upstream/evaluation/image/infer_qwen_image_bench.py --no_skills` 即基模口径；
`infer_longtextbench_noagent.py` 同上。加技能的两个入口分别是
`infer_qwen_image_bench.py`（默认启用技能）与 `infer_longtextbench.py`。

## 复现

生成需要 OpenAI 兼容的图像与语言接口；打分需要 GPU 与 27B 的 Q-Judge。环境变量填充
`upstream/configs/.env.example` 中的同名变量后导出，不写入仓库。

```bash
cd evaluation/image_generation_5151/upstream
python -m pip install -r requirements.txt

# 生成（以技能路由为例）
python evaluation/image/infer_qwen_image_bench.py --run-name gems_image --workers 4
python evaluation/image/infer_longtextbench.py --run-name gems_image --repeats 4 --workers 4

# 感知分（五维）
python evaluation/qwen_image_bench/judge.py \
  --input outputs/qwen-image-bench/gems_image.jsonl \
  --model Qwen/Qwen-Image-Bench --hf-bench-repo Qwen/Qwen-Image-Bench

# 中文 OCR
torchrun --standalone --nproc-per-node=1 evaluation/longtext/evaluate_text_reward.py \
  --sample_dir outputs/longtextbench/images/gems_image --output_dir outputs/ocr/gems_image --mode zh
cat outputs/ocr/gems_image/results_chunk*.jsonl > outputs/ocr/gems_image/results.jsonl

# 汇总
python evaluation/report_scores.py image \
  --qwen-scores outputs/qwen-image-bench/gems_image_bench_scores.json \
  --ocr outputs/ocr/gems_image/results.jsonl
```

只复核已有分数、不重新生成时：

```bash
python verify_scores.py            # 复算 CSV 中的综合分
python verify_scores.py <csv 路径>
```

`verify_scores.py` 只读 CSV，用标准库实现，不加载 `upstream/` 中的任何模块。

## 结果文件

`results/` 只保留汇总层级的小文件（合计 28 KB），逐样本产物保留在公开数据集
[MewtwoX23/AIGC_PKU](https://huggingface.co/datasets/MewtwoX23/AIGC_PKU)。

| 文件 | 内容 |
|---|---|
| `results/image_report.csv` | 9 个方法的感知分、中文 OCR、综合分 |
| `results/qwen_image_bench_{gems,scope}_scores.json` | 五个一级维度及二级、三级得分 |
| `results/longtext_bench_{gems,scope,gpt_image_2}_scores.json` | OCR 汇总与样本数 |
| `results/release_counts.json` | 数据集各目录样本数 |
| `results/SOURCES.md` | 每个文件在数据集中的来源，以及未收入仓库的逐样本文件清单 |

`verify_scores.py` 复算两项内容：综合分是否等于感知分与 OCR 的均值；感知分是否等于五个一级维度的均值除以 100。
输入提示词、评测元数据与判分权重全部公开，按 `upstream/evaluation/README.md` 的命令可重新生成并打分。

## 与验收报告的对应

| 报告 | 本目录 |
|---|---|
| 3.10 生成质量评测（10 个模型/变体对比表） | `upstream/results/image_report.csv` |
| 3.10 评分公式（Perception、Overall） | `upstream/evaluation/qwen_image_bench/score_utils.py`、`upstream/evaluation/report_scores.py` |
| 3.10 工具链集成（SkillRouteImageGenerator） | `upstream/frameworks/GEMS_Image/` |
| 3.13 长链中的生图节点 | 同上，算子侧实现见 `dataflow/operators/core_vision/generate/skill_route_image_generator.py` |

## 数据与来源

- 生成图片、逐样本打分：Hugging Face `MewtwoX23/AIGC_PKU`。
- Qwen-Image-Bench 提示词与元数据：Hugging Face `Qwen/Qwen-Image-Bench`。
- LongText-Bench 提示词：见 `upstream/THIRD_PARTY_NOTICES.md`。
- 第三方组件与许可：`upstream/THIRD_PARTY_NOTICES.md` 与各框架目录下的 LICENSE。
