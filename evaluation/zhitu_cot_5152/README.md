# 5.1.5.2 图像/视频/文本到自然语言：ZhiTu-CoT-4B 中文评测

本目录对应需求 **5.1.5.2** 中 ZhiTu-CoT-4B 的评测部分：15 项中文图像理解基准上的生成、
判分与汇总代码，以及本次评测的结果文件。

## 结论

| 分组 | 基模 Qwen3.5-4B-Base | ZhiTu-CoT-4B | 提升 |
|---|---:|---:|---:|
| **15 项等权平均** | **64.93%** | **68.82%** | **+3.89 个百分点，相对 +6.00%** |
| 现实场景 6 项 | 74.57% | 77.24% | +2.68 个百分点，相对 +3.59% |
| 分析型 9 项 | 58.50% | 63.21% | +4.70 个百分点，相对 +8.04% |

输出效率：同一 16,384 token 预算下，平均输出由 2,179.0 降至 783.2 token，触顶率由 7.07% 降至 0.79%。

## 评测口径

| 项目 | 口径 |
|---|---|
| 数据 | 15 项基准，22,964 条，16,153 张原图，覆盖率 100% |
| 现实场景 6 项 | OSWorld_G、CV-Bench-2D、CV-Bench-3D、MMBench V1.1、RealWorldQA、CountBenchQA |
| 分析型 9 项 | SFE、MMMU val、ScienceQA、MathVista mini、MathVerse mini、LogicVista、VisuLogic、ChartQA、CharXiv reasoning |
| 判分 | 14 项用 CompassVerifier-7B 与官方 CV_PROMPT；OSWorld_G 按坐标与几何命中判分 |
| 有效答案 | 未生成有效最终答案的样本计错并计入分母 |
| 汇总 | 每项先算准确率，15 项等权宏平均；MMBench V1.1 采用逐行准确率 |
| 生成 | 开放思考，最大 16,384 token，贪心解码，重复惩罚 1.05，seed 42 |

本包为中文两组（基模、知图）；英文两组不在本包内。

## 结果文件

| 文件 | 内容 |
|---|---|
| `results/comparison.csv` | 15 项逐基准分数、分组均值、提升幅度 |
| `results/{base,zhitu}.report.json` | 每个模型的逐项准确率、样本数、平均输出 token、触顶率、覆盖率 |
| `results/{base,zhitu}.{predictions,scores}.complete.json` | 生成与判分的完整性清单（行数、模型、采样参数） |
| `results/evaluation_protocol.sha256` | 评测口径文件的哈希 |
| `results/MANIFEST.md` | 未入库的大文件清单、体积与 SHA256 |

逐样本产物（约 585 MB）不进仓库，清单见 `results/MANIFEST.md`。

## 复现

```bash
cd evaluation/zhitu_cot_5152/upstream
python -m pip install -r requirements-eval.txt
python -m zhitu.data --benchmarks-only --repo liataynat/ZhiTu \
  --revision 4c4e833167ce49be2e6874b9ced8ece307c26696 --root ./bench
# 权重按 metadata/evaluation_protocol.json 给出的仓库与 revision 下载到 models/{base,zhitu,compass}
CUDA_VISIBLE_DEVICES=0 python run_eval.py --root ./bench \
  --base ./models/base --zhitu ./models/zhitu --judge ./models/compass --output ./outputs
```

数据、模型权重均为公开仓库，revision 见 `upstream/metadata/evaluation_protocol.json`。
只复核已有结果时：

```bash
python verify_report.py
```

复算 15 项准确率与三个分组均值，校验相对提升，并打印平均输出 token 与触顶率。

## 与验收报告的对应

| 报告 | 本目录 |
|---|---|
| 3.11 评测方法（15 项、CompassVerifier、OSWorld-G） | `upstream/zhitu/score.py`、`upstream/zhitu/point_protocol.py` |
| 3.11 结果（64.93% → 68.82%） | `results/comparison.csv`、`results/*.report.json` |
| 3.11 输出效率（2,179.0 → 783.2 token） | `results/*.report.json` 的 `mean_output_tokens`、`length_limited_percent` |
