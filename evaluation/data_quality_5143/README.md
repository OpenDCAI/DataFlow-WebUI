# 5.1.4.3 指标 2：低质量数据转化率 / 高质量语料留存率 评测

> 需求条目：5.1.4.3「保障低质量数据转化率 ≥85%，高质量语料留存率 ≥90%」
> 评测方式（已与需求方确认）：取一个小规模公开数据集，**先**标注每条样本是高质量（HQ）还是低质量（LQ），
> 再用 DataFlow 算子搭的清洗流水线（通过 harness 引擎 `DataFlowEngine` 执行）处理，统计两项指标。

## 结论（先看这里）

两项指标在留出测试集（test）上都达标，调参集（dev）上也达标。

| 数据划分 | 样本数（HQ / LQ） | **高质量语料留存率**（目标 ≥90%） | **低质量数据转化率**（目标 ≥85%） | 其中：被删除 | 其中：被修复 | 未处理（漏网） |
|---|---|---|---|---|---|---|
| **test（留出，70%）** | 432（210 / 222） | **96.19%**（202/210）✅ | **95.50%**（212/222）✅ | 67.12%（149） | 28.38%（63） | 4.50%（10） |
| dev（调参，30%） | 176（90 / 86） | 97.78%（88/90）✅ | 95.35%（82/86）✅ | 65.12%（56） | 30.23%（26） | 4.65%（4） |

- test 上 18 条失败样本里有 12 条（HQ 6 条、LQ 6 条）是同一个原因：LLM 修复算子偶尔在输出外面多包一层
  `<escape>…</escape>`。我们**没有**为此改流水线再跑 test（不然就是看了 test 再调参），而是用严格规则把它们都记成失败。
  如果在 `unwrap` 节点里把 `<escape>` 也剥掉，test 上预计约为 HQ 99.0% / LQ 98.2%（见“已知问题”）。
- 流水线每个节点的 `conversion_rate`（引擎 `operators_detail` 里的字段）见下文“流水线”一节。

## 1. 指标定义（口径）

每条样本有一个 `id`，流水线跑完后按 `id` 和事先保存的标签对齐，每条样本的去向分三种：

- `removed`：被某个过滤节点删掉，不在最终输出里；
- `kept_unchanged`：保留下来，文本和输入一样（忽略空白差异）；
- `kept_modified`：保留下来，但文本被改过（规则清洗或 LLM 修复）。

**高质量语料留存率** = 被“保住”的 HQ 样本数 / HQ 样本总数。保住的条件：

- 样本被保留，**并且**下面两条满足一条：
  - 文本没被改动（`kept_unchanged`），或
  - 文本被改动（`kept_modified`），但独立评审模型对照原文判定“内容没丢、仍是高质量”（评分 ≥4/5），
    **并且**通过规则检查（见下）。

**低质量数据转化率** = 被“处理掉”的 LQ 样本数 / LQ 样本总数。处理掉 = **被删除** 或 **被修复**：

- 被删除：`removed`；
- 被修复：样本被保留，独立评审模型只看清洗后的文本，判定它是合格的高质量 SFT 样本（评分 ≥4/5），
  **并且**通过规则检查；
- 对 `near_duplicate`（近重复）这一类，“处理掉”的意思是它和它的原件**没有同时**留在输出里。

两个分项（删除率、修复率）都单独列出；混淆矩阵见第 5 节。

**自动评审方法**：
- 评审模型用 `gpt-5.6-sol`，temperature=0。它和流水线里的 `gpt-5.4-mini` 不是同一个模型。
  评审只针对被保留且被改动过的样本（HQ 中没被改动的不需要评审）；评审提示词写在 `evaluate.py` 里
  （`JUDGE_STANDALONE`、`JUDGE_PAIR`）。
- 规则检查：清洗后的文本里出现下面任何一项（且干净原文里本来没有）就算失败：
  - 任何标记标签（HTML 残留，或 `<think>`、`<escape>` 这类模型包装标签）；
  - HTML 实体、URL、邮箱、手机号 / 身份证号 / SSN / 银行卡号；
  - U+FFFD 乱码字符、噪声符号（■□◆★※@@## 等）；
  - 同一句话出现 ≥3 次；
  - 回答为空或少于 5 个字符。

## 2. 数据集

- **来源**：Alpaca-GPT4，英文 52,002 条、中文 48,818 条。数据出自 GPT-4-LLM 项目
  （<https://github.com/Instruction-Tuning-with-GPT-4/GPT-4-LLM>），许可证 CC BY-NC 4.0，仅用于评测。
  实际从 ModelScope 镜像 `AI-ModelScope/alpaca-gpt4-data-{en,zh}` 下载 `train.csv`，共约 120MB，
  存放在 `/data/hrm/eval-data/data_quality_5143/`，不进仓库。
- **样本格式**：每条样本拼成一个 `text` 字段，中文是“指令：…\n输入：…\n回答：…”，
  英文是“Instruction: …\nInput: …\nResponse: …”。另带一个稳定的 `id`。流水线只能看到 `id` 和 `text`，看不到标签。
- **规模**：共 608 条，中英各半。HQ 300 条（中、英各 150），LQ 308 条（11 类损坏 × 28 条，每类中、英各 14）。
- **划分**：按（标签、损坏类型、语言）分层，30% 作 dev、70% 作 test。近重复样本跟随它的原件所在的划分。
  dev 176 条（HQ 90 / LQ 86），test 432 条（HQ 210 / LQ 222）。
- **标签在跑流水线之前就定好并保存**：`results/labels.json`（每条样本的 id、划分、语言、标签、损坏类型）。
  另有每类各一条的示例：`sample_rows.jsonl`。

### 2.1 怎么得到 HQ（以及 LQ 的“干净原件”）

1. **规则预筛**：
   - 回答长度：中文 60–900 字，英文 200–2000 字符；
   - 文本里不含 URL、HTML、实体、乱码、邮箱、长串数字，不含代码块；
   - 中文样本的回答必须含有汉字。
2. **随机抽样**：种子 5143。
3. **独立模型审核**：用 `gpt-5.6-sol` 给候选样本打 1–5 分，只采用 ≥4 分的样本。
   - 中文审核了 500 条，通过 339 条，分数分布 1:5 / 2:43 / 3:113 / 4:170 / 5:169；
   - 英文审核了 400 条，通过 334 条，分数分布 1:1 / 2:19 / 3:46 / 4:115 / 5:219；
   - 也就是说，原始数据里约 1/4–1/3 的样本本身并不算高质量，所以要先剔除。
   - 审核分数随仓库保存在 `results/label_audit_scores.json`，重建数据集时不需要再调 API。

通过审核的样本中，前 150 条作 HQ，其余作为制造 LQ 的干净原件（每种语言 140 条）。
这样能保证 LQ 样本只要修复正确，就有可能被判为合格。

### 2.2 LQ 损坏配方（`build_dataset.py`，每条 LQ 只用一种）

| 类型 | 做法 | 现实对应 |
|---|---|---|
| `html_boilerplate` | 回答按段落包上 `<p>`，插入 `&nbsp;`；前后加导航栏 `<div class="nav">`、版权页脚、`<script>` 统计代码 | 网页抓取残留 |
| `ads_url` | 在段落中间和结尾各插一句广告 / 引流语（带 URL、微信号、短链接） | 广告、SEO 污染 |
| `pii` | 插入一句含姓名 + 手机号 / 邮箱 / 身份证号 / 住址 / 银行卡号的话 | 隐私泄露 |
| `mojibake` | 回答后 2/3 做编码损坏：中文用 UTF-8 字节按 GBK 解码，或随机丢字节产生 U+FFFD；英文随机翻转高位后按 latin-1 / UTF-8 解码 | 编码错误、传输损坏 |
| `repetition` | 从回答中挑一句，在截断处重复 8–14 次 | 生成退化、复读 |
| `truncation` | 回答只保留前 15–35%，并且停在句子中间 | 截断 |
| `empty_or_trivial` | 回答换成空串、“好的。”“N/A”“I don't know.”等 | 空回答、敷衍回答 |
| `irrelevant_answer` | 回答换成另一条无关样本的回答 | 问答错配 |
| `symbol_noise` | 随机插入约 1/8 长度的噪声符号（■□◆★※、零宽字符、全角空格等） | 符号噪声 |
| `near_duplicate` | 复制某条 HQ 样本，只改一处标点或空白；排在原件之后 | 近重复 |
| `mixed_noise` | 从 html / ads / pii / symbol 中随机挑两种叠加 | 复合噪声 |

## 3. 流水线（全部是 DataFlow 现有算子，由 harness 的 `DataFlowEngine().run` 执行）

节点是一条链 `html → entity → length → special → repeat → dedup → repair → unwrap → quality`：

| # | node_id | 算子 | 作用 | 参数 |
|---|---|---|---|---|
| 1 | `html` | `HtmlUrlRemoverRefiner` | 删除 URL 和 HTML 标签（修复型） | – |
| 2 | `entity` | `HtmlEntityRefiner` | 删除 HTML 实体（修复型） | – |
| 3 | `length` | `CharNumberFilter` | 删除过短样本 | threshold=20 |
| 4 | `special` | `SpecialCharacterFilter` | 删除含 U+FFFD、□ 等异常字符的样本 | – |
| 5 | `repeat` | `NgramFilter` | 按 5-gram 去重比例删除复读样本 | min_score=0.7, language=auto |
| 6 | `dedup` | `MinHashDeduplicateFilter` | 近重复去重（保留先出现的那条） | threshold=0.8, ngram=5 |
| 7 | `repair` | `PromptedRefiner`（gpt-5.4-mini） | LLM 最小化修复：删除广告 / 联系方式 / 隐私 / 网页残留 / 乱码片段 / 噪声符号 / 重复句，禁止改写或补写 | 提示词见 `pipeline_config.json` |
| 8 | `unwrap` | `PandasOperator`（harness 动态代码参数） | 剥掉 serving 层加的 `<think>…</think><answer>…</answer>` 包装（见已知问题 1） | `process_fn` 见 `run_pipeline.py` |
| 9 | `quality` | `PromptedFilter`（gpt-5.4-mini） | 1–5 分质量打分，保留 ≥ 阈值的样本 | **min_score=4**（在 dev 上选定） |

LLM serving：`APILLMServing_request`，模型 gpt-5.4-mini，max_workers=8，并额外设置 `reasoning_effort=none`
（作用见已知问题 1）。配置全部在 `pipeline_config.json`。

**各节点 conversion_rate（取自引擎 `operators_detail`，test 划分）：**

| 节点 | in | out | conversion_rate |
|---|---|---|---|
| html / entity | 432 | 432 | 1.0 / 1.0 |
| length | 432 | 431 | 0.9977 |
| special | 431 | 388 | 0.9002 |
| repeat | 388 | 372 | 0.9588 |
| dedup | 372 | 351 | 0.9435 |
| repair / unwrap | 351 | 351 | 1.0 / 1.0 |
| quality | 351 | 281 | 0.8006 |

dev 划分：176 → 176 → 176 → 158 → 151 → 145 → 145 → 145 → 119。

## 4. 调参过程（只在 dev 上进行）

1. **v1**（初版，quality 阈值 4，没有 `unwrap` 节点）：dev 上 HQ 留存率只有 67.8%（按最终的严格规则计）。
   查原因发现，145 条 LLM 修复输出里有 48 条被包成了 `<think>…</think><answer>…</answer>`。
   这是 DataFlow 的 API serving 遇到网关返回 `reasoning_content` 时自动加的包装，它污染了写回的数据，
   也干扰了打分。修复办法有两个：serving 加 `reasoning_effort=none`，包装降到 2/145；
   再加 `unwrap` 节点把剩下的包装剥掉。
2. **v2**（加了 `unwrap`）：先把 `quality_min_score` 设成 0，让所有样本都带着分数保留下来，
   再离线模拟不同阈值（`DQ_SIM_MIN_SCORE`）：

   | quality 阈值 | dev HQ 留存率 | dev LQ 转化率 |
   |---|---|---|
   | ≥3 | 97.78% | 88.37% |
   | **≥4（选用）** | **96.67%** | **90.70%** |
   | ≥5 | 86.67% ❌ | 94.19% |

   结论是阈值取 4，两项都有余量。规则过滤器的阈值（字符数、n-gram、MinHash）在 dev 上没有误删任何 HQ，所以保持初值不变。
3. **final**：冻结配置，dev 和 test 各跑一遍（两个划分分别跑，近重复检测只在同一划分内进行）。

## 5. 结果明细（final）

### 5.1 混淆矩阵（标签 × 去向）

| test | removed | kept_unchanged | kept_modified | 合计 |
|---|---|---|---|---|
| HQ | 2 | 201 | 7 | 210 |
| LQ | 149 | 1 | 72 | 222 |

| dev | removed | kept_unchanged | kept_modified | 合计 |
|---|---|---|---|---|
| HQ | 1 | 88 | 1 | 90 |
| LQ | 56 | 1 | 29 | 86 |

按“保留 / 删除”二分（test）：HQ 保留 208、删除 2；LQ 保留 73、删除 149。
LQ 保留下来的 73 条里，63 条判为修复成功，10 条漏网。
HQ 被改动的 7 条中有 6 条判为损坏，原因都是 `<escape>` 包装。

### 5.2 分语言（test）

| 语言 | HQ 留存率 | LQ 转化率 |
|---|---|---|
| zh | 99.05% | 95.50% |
| en | 93.33% | 95.50% |

### 5.3 分损坏类型（test，每类 20 条；近重复 22 条）

| 类型 | 处理率 | 删除 | 修复 | 漏网 | 主要由哪个节点删除 |
|---|---|---|---|---|---|
| html_boilerplate | 90% | 0 | 18 | 2 | （规则 + LLM 修复） |
| ads_url | 95% | 0 | 19 | 1 | （规则 + LLM 修复） |
| pii | 80% | 0 | 16 | 4 | （LLM 修复） |
| mojibake | 95% | 18 | 1 | 1 | special 13, quality 5 |
| repetition | 100% | 20 | 0 | 0 | repeat 16, quality 4 |
| truncation | 100% | 20 | 0 | 0 | quality 20 |
| empty_or_trivial | 100% | 20 | 0 | 0 | quality 19, length 1 |
| irrelevant_answer | 100% | 20 | 0 | 0 | quality 20 |
| symbol_noise | 100% | 20 | 0 | 0 | special 20 |
| near_duplicate | 95.5% | 21 | 0 | 1 | dedup 21 |
| mixed_noise | 95% | 10 | 9 | 1 | special 10 |

可以看出：能修的问题（网页残留、广告、隐私）主要靠“规则清洗 + LLM 修复”保住内容；
修不了的问题（截断、空回答、答非所问、乱码、复读、近重复）则由规则过滤器和 LLM 质量过滤删除。

### 5.4 失败样例（完整列表见 `results/failure_examples.json`）

- **`<escape>` 包装（test 12 条，占失败的一半）**：例如 s0102（HQ），gpt-5.4-mini 修复时把整条样本原样输出，
  但前后多了 `<escape>` 和 `</escape>`。评审给了 4 分（内容没变），规则检查判失败。
  pii 类 4 条漏网中有 3 条是这个原因：隐私其实已经删干净了。
- **原件本身质量一般**（s0031、s0097、s0388）：广告、隐私被正确删掉，但评审认为回答本身不完整或太泛（2 分）。
  这些样本的原件在标注审核时得了 4 分，属于两个模型之间的判断分歧（标签噪声）。
- **截断后修复不完整**（s0097）：去掉 HTML 后剩下的回答末尾缺引号，评审判为截断。
- **近重复漏检**（s0263）：原件很短（约 60 字），只改了一个标点，MinHash（阈值 0.8）没有判成重复。
- **HQ 被质量过滤误删**（test s0151、s0580，dev s0003）：gpt-5.4-mini 打了 <4 分，而审核模型给了 ≥4 分。

## 6. 已知问题 / 发现（没有改 harness 或算子代码，只在这里报告）

1. **DataFlow API serving 会把推理内容混进输出**：`dataflow/serving/_bounded_api_worker.py::format_api_response`
   在网关返回 `reasoning_content` 时，把回复改写成 `<think>{reasoning}</think>\n<answer>{content}</answer>`。
   - 对于把 LLM 输出写回数据的算子（`PromptedRefiner` 等），这会直接污染数据。
     本评测 v1 中有 33% 的修复输出被这样包装，HQ 留存率从约 97% 掉到 68%。
   - `PromptedEvaluator._parse_scores` 取的是文本里第一个数字，think 段里的数字也可能被误当成分数。
   - 建议：serving 增加一个开关（例如 `include_reasoning=False`），或者至少让 refine 类算子只取 answer 部分。
   - 本评测的规避办法：`reasoning_effort=none`，再加一个 `unwrap` 节点（PandasOperator）。
2. **gpt-5.4-mini 偶尔在输出外面包一层 `<escape>…</escape>`**：test 的修复输出中有 16/351 条（约 4.6%），
   dev 中也有。这是模型或网关的行为。发现时 test 已经跑完，为了避免看了 test 再调参，没有改流水线重跑。
   修正办法：在 `unwrap` 的 `process_fn` 里同时剥掉 `<escape>`。
3. 读代码时注意到、但本评测没有触发的问题：
   - `HtmlUrlRemoverRefiner` 用 `<.*?>` 删除标签，会误删正文里形如 `a < b > c` 或 `List<int>` 的内容。
     本评测的 HQ 预筛排除了含 `<` 标签的样本，所以这一点没有被测到。
   - `AlpagasusSampleEvaluator` 用 `float(score_line.split()[0])` 解析分数，模型首行不是纯数字时会抛异常。
     因此本评测改用 `PromptedFilter`。

## 7. 局限

- LQ 是按配方人工制造的损坏，不是天然的低质量数据，分布比真实网页数据更“干净、可识别”。
  因此本结果说明的是这条流水线对这 11 类常见问题的处理能力，不能代表任意语料上的表现。
- HQ 标签来自 GPT 系列模型的审核，流水线里的打分模型也是 GPT 系列，可能存在“口味一致”带来的偏乐观。
  评审模型和流水线模型不是同一个，并且加了规则检查，这能缓解一部分，但不能完全消除。
- “修复成功”由 LLM 评审 + 规则判定，没有人工复核。`results/failure_examples.json`
  和 `/data/hrm/eval-data/data_quality_5143/run_*_final/per_sample_final.json` 可以用来抽查。
- 样本量较小（test 432 条）。按二项分布估算，HQ 留存率 96.2%（n=210）的 95% 置信区间约为 92.6%–98.1%，
  LQ 转化率 95.5%（n=222）约为 91.9%–97.5%，下限都高于目标。

## 8. 复现

```bash
ssh aplean-remote
cd /data/hrm/mm-df-harness/backend
source /data/hrm/claude-tmp/.mm_api_env && export MM_API_BASE MM_API_KEY
P=/data/hrm/.venv-mm/bin/python; E=../evaluation/data_quality_5143

# 1) 下载数据并构建带标签的样本集（使用仓库里保存的审核分数，结果逐字节一致、不调用 API；
#    设 DQ_REAUDIT=1 会重新做 LLM 审核）
$P $E/build_dataset.py

# 2) 通过 harness 引擎跑流水线（使用 pipeline_config.json：tag=final, quality_min_score=4）
$P $E/run_pipeline.py test      # 约 10 分钟、约 700 次 gpt-5.4-mini 调用
$P $E/run_pipeline.py dev

# 3) 评审 + 计算指标（每个划分约 30–80 次 gpt-5.6-sol 调用，结果有缓存）
$P $E/evaluate.py test final
$P $E/evaluate.py dev final
$P $E/summarize.py              # 生成 results/summary.json、failure_examples.json、sample_rows.jsonl

# 可选：dev 上的阈值扫描（先把 pipeline_config.json 里的 quality_min_score 改成 0、tag 改成 v2，再跑 dev）
#   for k in 3 4 5; do DQ_SIM_MIN_SCORE=$k $P $E/evaluate.py dev v2; done
```

数据和中间产物都放在 `/data/hrm/eval-data/data_quality_5143/`（不入库），其中 `run_<split>_<tag>/` 目录包含：

- 引擎缓存、每个节点的输出；
- `pipeline_summary.json`：节点统计，以及每个节点之后留下的 id；
- `final.json`、`repair_text.json`；
- 评审缓存 `judge_cache.json`；
- 逐条判定 `per_sample_<tag>.json`。

## 9. 文件清单

| 文件 | 说明 |
|---|---|
| `build_dataset.py` | 下载、预筛、审核、制造损坏、划分数据，写出标签 |
| `run_pipeline.py` | 通过 harness `DataFlowEngine` 执行清洗 DAG |
| `pipeline_config.json` | 流水线最终配置（阈值、提示词、serving 参数） |
| `evaluate.py` | 评审 + 规则检查 + 指标计算 |
| `summarize.py` | 汇总 |
| `sample_rows.jsonl` | 每种语言、每种类型各一条示例 |
| `results/labels.json` | 608 条样本的预先标签 |
| `results/label_audit_scores.json` | 标注审核分数 |
| `results/metrics_{dev,test}_final.json` | 最终指标 |
| `results/metrics_dev_v1.json`、`results/metrics_dev_v2_sim{3,4,5}.json` | 调参过程记录 |
| `results/summary.json` | 汇总 |
| `results/failure_examples.json` | 所有失败样本 |

**API 用量（约）**：
- gpt-5.6-sol 约 1,500 次：标注审核约 1,280 次（第一次审核因为没有缓存、样本不够而中断，浪费了 377 次），评审约 220 次；
- gpt-5.4-mini 约 1,650 次：流水线 4 次全量运行，加上冒烟测试。
