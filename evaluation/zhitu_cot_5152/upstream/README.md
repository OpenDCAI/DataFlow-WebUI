# 知图中文图像理解评测

根目录的 `comparison.csv` 是两位小数成绩表。`output/` 收录 2026 年 11 月 16 日正式中文评测的逐题回答、判分和完整精度汇总。逐题输出来自历史归档，成绩由交付版汇总函数复算。下方命令将重新评测结果写入 `rerun_outputs/`。

本项目在同一套 15 项中文图像理解 benchmark 上运行 Qwen3.5-4B-Base 和知图 ZhiTu-CoT-4B，分别生成回答、逐题评分并计算提升幅度。每个模型评测 22,964 条，涉及 16,153 张原图。

## 环境与数据准备

在 Linux、NVIDIA GPU 和适配的 CUDA 驱动环境中执行。候选模型与裁判模型依次加载。以下示例使用单张可容纳模型及 131,072-token 上下文配置的 GPU。先在独立 Python 环境中安装依赖，再下载冻结评测集。命令从本包根目录运行。

```bash
python -m pip install -r requirements-eval.txt
python -m zhitu.data --benchmarks-only --repo liataynat/ZhiTu \
  --revision 4c4e833167ce49be2e6874b9ced8ece307c26696 --root ./bench
```

下载约 1.02 GB 的题目、图片分片和冻结提示文件。程序会解包原图、校验哈希并检查全部题目及图片覆盖。基模和知图使用同一批原图和中文提示。[冻结评测集](https://huggingface.co/liataynat/ZhiTu/tree/4c4e833167ce49be2e6874b9ced8ece307c26696/benchmarks/mvr15)

## 模型准备与运行

准备下列三个本地模型目录。知图主库还含训练数据，以下命令按根目录模型文件名下载权重和配置。

```bash
hf download Qwen/Qwen3.5-4B-Base --revision 1001bb4d826a52d1f399e183466143f4da7b741b --local-dir ./models/base
hf download liataynat/ZhiTu --revision 4c4e833167ce49be2e6874b9ced8ece307c26696 \
  --include model.safetensors config.json generation_config.json tokenizer.json tokenizer_config.json \
  preprocessor_config.json processor_config.json special_tokens_map.json added_tokens.json \
  chat_template.jinja chat_template.json merges.txt vocab.json tokenizer.model --local-dir ./models/zhitu
hf download opencompass/CompassVerifier-7B --revision 8fee654b23ec971ad4a5c6d69bd99cf0f0188197 --local-dir ./models/compass
CUDA_VISIBLE_DEVICES=0 python run_eval.py --root ./bench --base ./models/base \
  --zhitu ./models/zhitu --judge ./models/compass --output ./rerun_outputs
```

运行入口校验基模、知图及 Compass 的权重哈希。知图生成前会自动重建正式评测时使用的推理目录，包括与基模一致的图像预处理配置及当时的分词器配置，逐文件核对历史 SHA256。权重通过文件链接读取。

将 `CUDA_VISIBLE_DEVICES` 改为实际分配的卡号。`rerun_outputs/` 中包括两个模型各自的原始回答、逐题判分、覆盖率报告，以及包含单项和均值的 `comparison.csv`。每轮新评测使用新的输出目录。同一轮中断后可用原命令和原目录续跑。正式评测使用七张 A100 分片，示例用单卡依次运行两组。硬件和批次编排可能影响新生成的个别回答或裁判输出。

## 评分口径

| 项目 | 实现与口径 |
|---|---|
| 生成 | [generate.py](zhitu/generate.py) 按原顺序输入图片和冻结的提示 token，接开放思考前缀。生成上限 16,384 token，贪心解码，重复惩罚 1.05，seed 42。 |
| 最终答案提取 | [protocol.py](zhitu/protocol.py) 提取思考结束后的最终答案。找不到有效最终答案的作答计错并计入分母。 |
| OSWorld-G Original | [point_protocol.py](zhitu/point_protocol.py) 按原生提示生成坐标，将 0–1000 归一化坐标映射回原图，按标注矩形、多边形或拒答目标判分。 |
| 其余 14 项 | [score.py](zhitu/score.py) 用 CompassVerifier-7B、官方 CV_PROMPT、冻结的原英文裁判问题及参考答案评判候选的最终答案。判决 A 计对。裁判输出上限 2,048 token，上下文 32,768 token。 |
| 汇总 | [report.py](zhitu/report.py) 检查完整覆盖并按 benchmark 等权计算宏平均。MMBench V1.1 主表采用逐行准确率。全轮换通过率单独列在诊断字段。相对提升按（知图均值 − 基模均值）÷ 基模均值计算。 |

**现实场景 6 项**包括 OSWorld-G Original、CV-Bench-2D、CV-Bench-3D、MMBench V1.1、RealWorldQA、CountBenchQA。

**分析型 9 项**包括 SFE、MMMU val、ScienceQA、MathVista mini、MathVerse mini、LogicVista、VisuLogic、ChartQA、CharXiv reasoning。

裁判提示与判决解析沿用 [CompassVerifier-7B](https://huggingface.co/opencompass/CompassVerifier-7B)。基模采用 [Qwen3.5-4B-Base](https://huggingface.co/Qwen/Qwen3.5-4B-Base) 的 Apache-2.0 许可。各 benchmark 的原图、题目和标注适用各自的许可条款。
