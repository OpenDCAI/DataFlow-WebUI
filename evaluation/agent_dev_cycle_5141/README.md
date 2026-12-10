# 5.1.4.1 自然语言 → 算法代码：基于 agent 的开发周期评测

## 结论（先看这里）

**达标。** 19 个中文自然语言数据处理需求（规则清洗、LLM 处理、多算子组合、需要新写并注册算子四类），由脚本 agent 通过
DataFlow-Harness 的 MCP 工具在无人参与的情况下完成：

| agent 模型 | 首次即成功 | 两次内成功 | 交付耗时中位数 | 最长 | 开发周期缩短（对人工基线） |
|---|---|---|---|---|---|
| gpt-5.4-mini（默认） | 18/19 | **19/19** | **3.0 分钟** | 11.6 分钟 | **93.0%** |
| gpt-5.6-sol | 19/19 | **19/19** | **0.7 分钟** | 5.5 分钟 | **98.0%** |

- 目标“开发周期缩短 ≥ 60%”：两种模型在全部四类任务上都超过 87%。人工基线是估算值（第 2 节），即使把基线全部减半，
  gpt-5.4-mini 仍缩短约 86%。
- 目标“分钟级交付”：所有任务都在 12 分钟内交付了已在平台上跑通、输出通过自动检查的 pipeline；4 个“需新写算子”的任务，
  agent 都先检索了算子库、再按算子契约写出新算子并通过 `register_operator` 注册后使用。

## 1. 对应需求与指标

| 需求条目 | 指标 | 本评测的口径 |
|---|---|---|
| 5.1.4.1 自然语言生成算法代码 | 开发周期缩短 ≥ 60% | 开发周期缩短率 = 1 − agent 有效耗时 ÷ 人工基线耗时（按任务求和） |
| 同上 | 分钟级交付 | agent 从拿到中文需求到交付"已在平台成功运行、输出合格"的 pipeline 的墙钟时间 |

- **成功**：agent 交付的那次执行（`finish(task_id)` 指定）状态为 completed，且最终输出通过该任务的自动检查器（见 `tasks.py`）。
  “需新写算子”类任务还要求：pipeline 中实际使用了 agent 在本次运行中通过 `register_operator` 注册的新算子。
- **agent 耗时**：墙钟时间，包含 LLM 思考、全部工具调用和 pipeline 实际运行（含 pipeline 内的 LLM 调用）。
  网关故障导致的重试等待（见“局限”）单独记录在 `infra_wait_s`，不计入。
- **有效耗时（保守算法）**：每个任务最多跑 2 次（第 1 次失败才跑第 2 次），两次耗时都计入；
  如果两次都失败，则认为工程师还要从头手工完成，有效耗时 = agent 已花时间 + 完整人工基线。

## 2. 人工基线（估算，未做真人实验）

按需求方意见，涉及人的部分不做严格对照实验。基线是**一名已熟悉 DataFlow 的工程师**完成同类任务的估算时间，
只算"写 pipeline + 调通 + 自查输出"，不含需求沟通、环境搭建、学习框架的时间，因此是偏保守（偏短）的估计：

| 任务类别 | 基线（分钟） | 拆分依据 |
|---|---|---|
| 规则清洗/过滤（单算子） | 30 | 看需求和样例数据 5 + 在算子库中找算子、读参数签名 10 + 写 pipeline 脚本/配置 5 + 运行并检查输出 5 + 一次小调试 5 |
| 单步 LLM 处理 | 45 | 上述流程 + 配置 serving/API key 5 + 写提示词并按输出调一两轮 10 |
| 多算子组合（2–3 步） | 75 | 2–3 个算子的检索与签名核对 20 + 字段流衔接 10 + 写配置 10 + 运行与两轮调试 25 + 检查输出 10 |
| 需新写并注册算子 | 120 | 确认库中没有可复用算子 15 + 按算子契约编写算子类（get_desc 双语、storage 读写、输入列校验）30 + 注册/导入与单测 30 + 接入 pipeline 运行 15 + 调试 20 + 检查 10 |

估算值在 `tasks.py` 的 `BASELINE_MIN` 中，可直接修改后重算（`python summarize.py`）。
若评审认为基线应更短，可据下表“agent 有效耗时”自行换算：只要基线高于 agent 有效耗时的 2.5 倍即满足 ≥60%。

## 3. 任务集

19 个小型中文数据处理需求（`tasks.py`），每个附 3–8 行输入 JSONL 和一个自动检查器：

| 类别 | 任务 |
|---|---|
| 规则清洗/过滤（5） | R1 过滤少于 20 字的记录；R2 去 HTML 标签和网址；R3 完全重复去重；R4 按 lang/score 条件筛选；R5 去 emoji 并合并多余空格 |
| 单步 LLM（6） | L1 英译中；L2 30 字内新闻摘要；L3 情感三分类（与人工标注比对，准确率 ≥80%）；L4 常识问答（关键词命中）；L5 抽取城市名；L6 结合指令与回答打分并只保留 ≥4 分 |
| 多算子组合（4） | C1 先按长度过滤再翻译；C2 去 HTML 后生成问题与答案；C3 去短评→情感判断→只留负面；C4 Alpaca 转 messages 对话格式 |
| 需新写算子（4） | N1 手机号脱敏；N2 统计汉字个数；N3 解析各种写法的价格字符串；N4 标签列表拼接 |

数据全部为本评测手写的小样例（无外部数据集、无许可问题），随脚本提交。

## 4. 方法

- **被测系统**：DataFlow-Harness（`backend/`，分支 `integrate/kps-operators`）。脚本在进程内构建 harness 的真实 FastAPI 路由，
  并用 `app.mcp_server.create_mcp_server` 生成与线上一致的 MCP 工具白名单和工具描述，工具调用走 FastApiMCP 自身的
  `_execute_api_tool`，与 Claude Code 等 MCP 客户端调用线上服务走的是同一套代码（只是省去 JSON-RPC 传输）。
  registries、缓存、算子缓存、`register_operator` 写入目录全部重定向到临时目录，不改动仓库。
- **agent**：一个极简脚本 agent（`agent.py`）：网关上的 LLM + OpenAI tool-calling，系统提示词 = harness 自带 skill
  `generating-dataflow-pipeline` 与 `dataflow-operator-builder`（含 operator-contract、registration-via-mcp 参考文档与算子模板），
  用 harness 自己的 skill 渲染器以 MCP 模式渲染。全程无人参与，agent 被告知不能提问；最多 40 轮。
- **模型**：agent 用 `gpt-5.4-mini`（默认，便宜）与 `gpt-5.6-sol`（强）各跑一遍；pipeline 中 LLM 算子统一使用平台上注册的
  `APILLMServing_request`（`gpt-5.4-mini`，`reasoning_effort=none`）。
- 每个任务每次运行都在全新的临时 registries 中进行（数据集、serving、pipeline、任务记录、已注册算子均清空）。
- 未使用 `execute_pipeline_async`：异步执行会把任务交给 Ray worker 进程，worker 读取的是 harness 默认配置（真实 registries），
  不在本评测的临时环境里；同步 `execute_pipeline` 运行的是同一个 DataFlowEngine。

## 5. 结果

### gpt-5.4-mini（默认模型）

pass@1 18/19，pass@2 19/19；开发周期缩短 93.0%；成功任务 agent 耗时中位数 2.99 分钟；token 约 805 万输入 + 20 万输出（19 个任务、20 次运行合计）。

| 类别 | 任务数 | 首次成功 | 两次内成功 | 人工基线(分钟) | agent 有效耗时(分钟) | 缩短 |
|---|---|---|---|---|---|---|
| 规则清洗/过滤 | 5 | 5 | 5 | 150 | 13.4 | 91.1% |
| 单步 LLM 处理 | 6 | 5 | 6 | 270 | 33.8 | 87.5% |
| 多算子组合 | 4 | 4 | 4 | 300 | 16.5 | 94.5% |
| 需新写并注册算子 | 4 | 4 | 4 | 480 | 20.2 | 95.8% |
| **合计** | 19 | 18 | 19 | 1200 | 83.9 | **93.0%** |

| 任务 | 首次 | 两次内 | agent 分钟 | 对话轮次 | 工具调用 | agent 选用/新写的算子 |
|---|---|---|---|---|---|---|
| R1 | ✓ | ✓ | 0.98 | 8 | 12 | GeneralFilter |
| R2 | ✓ | ✓ | 2.73 | 12 | 24 | PandasOperator |
| R3 | ✓ | ✓ | 1.38 | 10 | 13 | HashDeduplicateFilter, GeneralFilter |
| R4 | ✓ | ✓ | 7.23 | 10 | 13 | GeneralFilter |
| R5 | ✓ | ✓ | 1.03 | 10 | 15 | PandasOperator |
| L1 | ✓ | ✓ | 1.57 | 8 | 12 | TranslationGenerator |
| L2 | ✓ | ✓ | 7.62 | 20 | 30 | PromptedGenerator, PandasOperator |
| L3 | ✓ | ✓ | 5.78 | 20 | 24 | PromptedGenerator, PandasOperator |
| L4 | ✓ | ✓ | 2.99 | 14 | 17 | PromptedGenerator |
| L5 | ✓ | ✓ | 4.26 | 18 | 25 | PromptedGenerator, PandasOperator |
| L6 | ✗ | ✓ | 11.57（两次合计） | 33 | 47 | FormatStrPromptedGenerator, PandasOperator, GeneralFilter |
| C1 | ✓ | ✓ | 2.07 | 11 | 20 | GeneralFilter, TranslationGenerator |
| C2 | ✓ | ✓ | 10.43 | 23 | 35 | PandasOperator, ShortTextSingleQAGenerator（agent 自行新写并注册） |
| C3 | ✓ | ✓ | 2.65 | 11 | 18 | GeneralFilter, PromptedFilter |
| C4 | ✓ | ✓ | 1.34 | 9 | 12 | AlpacaMessagesGenerator |
| N1 | ✓ | ✓ | 9.20 | 10 | 15 | MobilePhoneMaskRefiner（新写） |
| N2 | ✓ | ✓ | 4.94 | 11 | 16 | ChineseCharacterCountOperator（新写） |
| N3 | ✓ | ✓ | 3.76 | 11 | 18 | PriceStringToFloatOperator（新写） |
| N4 | ✓ | ✓ | 2.27 | 10 | 16 | TagsListToStringOperator（新写） |

L6 第 1 次失败原因：打分偏严，3 条好样本只保留了 1 条（检查器要求至少保留 2 条且剔除全部 3 条坏样本）；第 2 次运行通过。

### gpt-5.6-sol（强模型）

pass@1 19/19；开发周期缩短 98.0%；成功任务 agent 耗时中位数 0.71 分钟；token 约 536 万输入 + 3.5 万输出。

| 类别 | 任务数 | 首次成功 | 人工基线(分钟) | agent 有效耗时(分钟) | 缩短 |
|---|---|---|---|---|---|
| 规则清洗/过滤 | 5 | 5 | 150 | 2.8 | 98.1% |
| 单步 LLM 处理 | 6 | 6 | 270 | 13.4 | 95.0% |
| 多算子组合 | 4 | 4 | 300 | 5.3 | 98.2% |
| 需新写并注册算子 | 4 | 4 | 480 | 2.7 | 99.4% |
| **合计** | 19 | 19 | 1200 | 24.2 | **98.0%** |

逐任务数据见 `results/summary.json`。

原始记录：`results/raw_<model>_{A,B}.jsonl`（每次运行一行：成功与否、检查器理由、耗时、轮次、工具调用数、token、所用算子）；
汇总：`results/summary.json`。每次运行的完整轨迹在服务器 `/data/hrm/eval-data/agent_dev_cycle_5141/work/*/runs/<任务>_a<次>/trajectory.jsonl`（未提交，体积大）。

## 6. 局限与说明

- 人工基线是估算，不是实测；已尽量取偏短的数值，并给出拆分依据与换算方法。
- 任务规模小（每个 3–8 行数据），衡量的是"把需求变成能跑通的 pipeline"的开发时间，不含大规模数据上的运行时间。
- 检查器是规则化的；LLM 类任务的检查是“格式/语言/关键词/少量人工标注”的弱检查，不评价文风等主观质量。
- agent 的耗时受服务器负载与网关延迟影响（评测期间服务器负载很高），数字偏保守。
- 评测期间网关的 `gpt-5.4-mini` 线路间歇性地丢弃请求中的 `tools` 与 system 提示（返回的 prompt_tokens 只有个位数）。
  脚本把这种情况识别为基础设施故障：等待重试，重试等待时间不计入耗时；若一直失败则该次运行不记录、稍后重跑
  （`run_all.sh` 会自动续跑）。这不是 agent 或 harness 的失败。
- 任务都是小而明确的需求，成功率接近 100% 说明“常见数据处理需求”这一档 agent 已能稳定完成；更复杂、需求含糊的任务未覆盖。
- 两个模型的成绩来自同一批任务各跑一遍（失败才跑第二次），没有多次重复取平均。
- 平台 chat serving 需设 `reasoning_effort=none`：网关的 gpt-5.4-mini 在 temperature=0 时会返回 `reasoning_content`，
  DataFlow 的 `APILLMServing_request` 会把它拼成 `<think>…</think><answer>…</answer>` 写进数据字段，导致下游过滤/打分出错
  （已在评测前用基准 pipeline 实测确认，并通过 serving 参数关闭；该现象偶发仍可能出现）。

## 7. 复现

```bash
ssh aplean-remote
source /data/hrm/claude-tmp/.mm_api_env          # 提供 MM_API_BASE / MM_API_KEY（不要打印 key）
cd /data/hrm/mm-df-harness/evaluation/agent_dev_cycle_5141
bash run_all.sh                                    # 两个模型、19 个任务，结束后自动汇总
# 只跑某些任务/某个模型：
cd ../../backend && /data/hrm/.venv-mm/bin/python ../evaluation/agent_dev_cycle_5141/run_dev_cycle.py \
    --model gpt-5.4-mini --tasks R1,N2 --out /tmp/x.jsonl
python ../evaluation/agent_dev_cycle_5141/summarize.py   # 由 results/raw_*.jsonl 重算 summary.json
```

文件：`harness_env.py`（进程内 harness + MCP 工具环境）、`agent.py`（脚本 agent）、`tasks.py`（任务、数据、检查器、基线）、
`run_dev_cycle.py`（评测驱动）、`summarize.py`（汇总）、`run_all.sh`（一键复现）。
