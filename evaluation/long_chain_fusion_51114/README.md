# 5.1.1.1.4 指标 5：长链融合 —— 多模态推理任务中性能提升 ≥ 5%（相对单模态基线）

## 结论（先看这里）

**达标。** 在公开基准 ScienceQA（测试集“带图题”子集，随机抽 400 题，单选题，自动判分）上：

| 方案 | 模型看到的信息 | 准确率 |
|---|---|---|
| 单模态基线（纯文本） | 题干 + 文字背景 + 选项 | **71.75%**（287/400） |
| **平台长链融合 pipeline** | 题干 + 文字背景 + 选项 + 图像转写文本（经 DAG 融合节点合并），再生成多步推理链 | **93.50%**（374/400） |
| 参考：VLM 直接看原图作答（不经 pipeline） | 题干 + 背景 + 选项 + 原图 | 95.50%（382/400） |

- **绝对提升 +21.75 个百分点**（95% 置信区间 +17.25 ~ +26.25，配对 bootstrap 1 万次）；
  **相对提升 +30.3%**（21.75 / 71.75）。无论按“绝对百分点”还是“相对百分比”口径，都远超 5% 的门槛。
- 显著性：McNemar 精确检验，融合方案答对而基线答错 93 题、反过来 6 题，p ≈ 4×10⁻²¹。
- 两种方案用**同一个作答模型**（gpt-5.4-mini）、**同一套推理提示词**，唯一区别是是否融合了图像转写出的文本，
  所以提升来自“跨模态融合”，而不是换了更强的模型。
- 融合方案已接近“直接看图”的 VLM 上限（93.5% vs 95.5%），说明图像 → 文本的转写 + 融合几乎没有丢失解题所需的视觉信息。

## 1. 指标定义

- 需求：5.1.1.1.4 跨模态数据对齐与融合，指标 5“长链融合：在多模态推理任务中，模型性能提升 ≥ 5%（相对单模态基线）”。
- 本评测口径：
  - **多模态推理任务**：ScienceQA 中必须结合图片才能可靠作答的科学题（地图、磁铁示意图、实验图、实物图等）。
  - **单模态基线**：同一作答模型只用文本（题干、文字背景 hint、选项）作答。
  - **长链融合**：平台 DAG 中一条分支把图像转成详细文本（视觉模态 → 文本模态），与题目文本在 merge 节点按 `id` 对齐融合，
    再由生成节点产出“复述问题 → 列出事实 → 逐项评估选项 → 结论”的多步推理链和最终答案。
  - **性能**：单选题准确率（最终行 `Answer: X` 与标准答案字母完全一致才算对；解析不出答案按错误计，本次两边都是 0 条解析失败）。
  - **提升**：同时报告绝对提升（百分点）和相对提升（%）。门槛 5% 两种口径都满足。

## 2. 数据集

| 项 | 内容 |
|---|---|
| 名称 | ScienceQA（Lu et al., NeurIPS 2022，“Learn to Explain: Multimodal Reasoning via Thought Chains for Science Question Answering”） |
| 来源 | HuggingFace `derek-thomas/ScienceQA`，test 分片 parquet（经 hf-mirror.com 下载，约 117 MB） |
| 许可 | CC BY-NC-SA 4.0（仅用于评测，不再分发图片） |
| 子集 | test 集 4241 题中带图片的 2017 题（即论文中的 IMG 子集） |
| 采样 | `pandas.sample(n=400, random_state=2026)`；自然科学 240、社会科学 153、语言科学 7；选项数 2–5 |
| 输入字段 | question、hint（文字背景，作为“文本模态上下文”，两种方案都给）、choices、image；**不使用** lecture / solution（它们含答案解析） |

## 3. 方法与 pipeline

### 3.1 平台 DAG（通过 harness `DataFlowEngine().run` 执行，与画布运行同一引擎）

```
                   ┌──────────────────────────────────────────────┐
 ScienceQA 400 题 ─┤ describe  PromptedVQAGenerator (VLM)          │  分支 A：图像 → 文本（image_desc，平均 379 词）
  (jsonl: 图片路径 │   图片 ──> 详细客观描述（文字/标注/地图高亮区/示意图） │
   + 题干/选项)    └──────────────────────────────────────────────┘
                   ┌──────────────────────────────────────────────┐            ┌──────────────────────────────┐
                   │ baseline  FormatStrPromptedGenerator (LLM)    │──┐         │ fuse  FormatStrPromptedGenerator │
                   │   仅文本作答 → baseline_response               │  ├─merge──>│  (merge_key=id) 题干+选项+    │
                   └──────────────────────────────────────────────┘  │  (id 对齐)│  image_desc → 多步推理链+答案 │
                    describe ──────────────────────────────────────────┘         └──────────────┬───────────────┘
                                                                                              │
                                                                     verify  PandasOperator：抽取答案，只保留与标准答案一致的推理链
                                                                     （拒绝采样 → 可直接用作“多模态长链推理数据集”）
```

- `describe` 与 `baseline` 都是根节点，读同一份数据；`fuse` 有两个上游，harness 自动物化 merge 文件
  （按 `id` 左连接，冲突列自动重命名为 `列名__baseline`）。
- 作答模型：`gpt-5.4-mini`（APILLMServing_request，温度 0）；图像转写 VLM：`gpt-5.4-mini`（APIVLMServing_openai，温度 0）。
- 图像转写提示词**与题目无关**（同一条提示词描述所有图片，不看问题、不许作答），避免把“VLM 直接答题”伪装成转写。
- 基线与融合的提示词除了多出一段 “Image description” 外完全一致，并都要求“信息不足时也必须选最可能的选项、不许拒答”
  （冒烟测试时发现不加这句基线会拒答，导致基线被不公平地压低，因此加上）。提示词全文见 `prompts.py`。

### 3.2 各节点转化率（harness `operators_detail` 原样记录）

| 节点 | 算子 | 输入 | 输出 | conversion_rate |
|---|---|---|---|---|
| describe | PromptedVQAGenerator | 400 | 400 | 1.000 |
| baseline | FormatStrPromptedGenerator | 400 | 400 | 1.000 |
| fuse（merge 节点） | FormatStrPromptedGenerator | 400 | 400 | 1.000 |
| verify | PandasOperator（答案校验过滤） | 400 | 374 | 0.935 |

verify 的 0.935 即融合方案的准确率：374 条推理链答案正确，被保留为校验过的长链数据。整条 pipeline 用时 88 分钟（共享网关较慢，4 并发）。

## 4. 结果

### 4.1 总体

见文首表格；完整数字在 `results/summary.json`。

### 4.2 按学科

| 学科 | 题数 | 基线 | 融合 | 直接看图（参考） |
|---|---|---|---|---|
| 自然科学 | 240 | 72.5% | 95.8% | 97.5% |
| 社会科学 | 153 | 69.9% | 89.5% | 92.2% |
| 语言科学 | 7 | 85.7% | 100% | 100% |

### 4.3 按题型（题数最多的 12 类）

| 类别 | 题数 | 基线 | 融合 |
|---|---|---|---|
| State capitals（地图找州首府） | 63 | 100% | 100% |
| Magnets（磁铁吸引/排斥、磁力大小） | 32 | 40.6% | 93.8% |
| Materials（物体共同属性） | 24 | 58.3% | 95.8% |
| Adaptations | 20 | 100% | 100% |
| Ecosystems | 16 | 81.3% | 87.5% |
| Basic economic principles | 16 | 81.3% | 75.0% |
| Solutions（溶液浓度） | 13 | 53.8% | 84.6% |
| Physical Geography | 13 | 15.4% | 92.3% |
| Atoms and molecules | 12 | 100% | 100% |
| Designing experiments | 11 | 100% | 100% |
| Particle motion and energy | 11 | 0% | 100% |
| English colonies in North America | 10 | 60% | 100% |

解读：凡是答案只在图里的题（磁铁朝向、粒子运动速度、地图高亮区域、物体颜色/材质），纯文本基线接近瞎猜，融合后大幅提升；
题干文字已足够的题（州首府、生物适应性、实验设计），两者都接近满分，融合不会帮倒忙。
唯一下降的是 Basic economic principles（16 题里差 2 题），这类题多为供需表格，转写偶有细节遗漏，属于小样本波动。

### 4.4 融合长链样例

`results/long_chain_samples.jsonl` 存了 40 条经校验的融合长链记录（优先选“基线答错、融合答对”的题），
字段：题目、选项、标准答案、图片出处（ScienceQA test 行号，图片不入库）、`image_desc`（图像转写）、
`fusion_response`（多步推理链 + 答案）以及对照的 `baseline_response`。这也是“构建多模态长链推理数据集”的演示。

示例（sqa_test_0056，Magnets，标准答案 A. repel）：
- 图像转写：“上方圆形磁铁 … 顶部 N、底部 S；下方磁铁 … 顶部 S、底部 N …”
- 融合推理链：“同极相斥、异极相吸 → 上方磁铁底部是 S，下方磁铁顶部是 S → 相对的是两个 S 极 → 排斥 → **Answer: A**”
- 纯文本基线：“题目没给出磁极方向，无法确定……选最可能的：吸引 → Answer: B”（错）

## 5. 局限

1. **评测的是“推理时融合”带来的提升，没有做训练。** 这里比较的是同一模型在“只给文本”和“给文本 + 融合后的图像信息”两种输入下的表现，
   证明的是平台融合链路产出的数据对多模态推理有效；“用融合数据微调后模型提升”需要 GPU 训练，不在本轮成本范围内。
2. 基线是“看不到图的模型”，对图像依赖强的题它只能靠常识猜测，因此提升幅度大；这是“相对单模态基线”这一指标定义本身的含义。
   为避免夸大，基线已被要求必须给出答案（不允许拒答），并且同样输出多步推理。
3. 样本 400 题（全 IMG 子集 2017 题的约 20%），置信区间见上；language science 只有 7 题，分学科数字仅供参考。
4. 图像转写与作答都用 gpt-5.4-mini，换模型数字会变；我们没有调提示词刷分（提示词只在冒烟测试后改过一次“禁止拒答”，对基线有利）。
5. ScienceQA 是英文、小学到高中难度的科学题；中文场景未在本条评测中覆盖。

## 6. 复现

在 aplean-remote 上：

```bash
cd /data/hrm/mm-df-harness/evaluation/long_chain_fusion_51114
bash run_all.sh 400            # 下载+抽样 → harness DAG → 直接看图参考 → 统计（约 1.5 小时）
# 分步：
/data/hrm/.venv-mm/bin/python prepare_data.py 400 2026                           # 数据 → /data/hrm/eval-data/long_chain_fusion_51114/
source /data/hrm/claude-tmp/.mm_api_env
cd ../../backend && /data/hrm/.venv-mm/bin/python ../evaluation/long_chain_fusion_51114/run_pipeline.py <work_dir> [limit]
/data/hrm/.venv-mm/bin/python direct_vlm_reference.py <direct_vlm.jsonl> [limit]   # 可选参考行
/data/hrm/.venv-mm/bin/python analyze.py <work_dir> [direct_vlm.jsonl]             # → results/
```

环境变量：`LCF_ANSWER_MODEL`、`LCF_VLM_MODEL`（默认均为 gpt-5.4-mini）、`LCF_DATA`（数据目录）。

## 7. 文件

| 文件 | 说明 |
|---|---|
| `prepare_data.py` | 下载 ScienceQA test、抽取 IMG 子集 400 题、导出图片与 jsonl |
| `prompts.py` | 图像转写、基线、融合、直接看图四套提示词，以及 verify 节点的过滤函数 |
| `run_pipeline.py` | 用 harness 引擎构建并运行 4 节点 DAG，记录各节点转化率 |
| `direct_vlm_reference.py` | 参考行：VLM 直接看原图作答（不属于 pipeline） |
| `analyze.py` | 判分、bootstrap 置信区间、McNemar 检验、分学科/题型统计、导出长链样例 |
| `run_all.sh` | 一键复现 |
| `results/summary.json` | 全部汇总数字（含 harness 运行摘要） |
| `results/long_chain_samples.jsonl` | 40 条融合长链样例 |

## 8. 运行中发现的问题（未改代码，仅记录）

- `PromptedVQAGenerator.run` 会跳过空的 `input_key` 行，但随后把较短的结果列表直接赋回整张表，若有空图片路径会因长度不一致报错
  （同类问题在 `PromptedGenerator` 里已用 `valid_positions` 修过，VQA 算子未同步）。
- `APIVLMServing_openai` 默认单请求超时 1800 秒、只依赖 openai 客户端自带的 2 次重试，单条请求最终失败会让整个节点失败；
  大批量运行时建议加逐行容错。
- 节点内 tqdm 进度条不进日志，长时间运行时难以看到进度。
