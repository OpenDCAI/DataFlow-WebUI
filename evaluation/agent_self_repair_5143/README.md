# 5.1.4.3 自驱动调试与自愈：常见运行错误自动修复评测（指标 1）

## 结论（先看这里）

**达标。** 30 个会在执行时真实报错的损坏 pipeline（覆盖 10 类常见运行错误），交给脚本 agent 在无人参与、最多 3 轮重新执行的条件下自行诊断修复：

| agent 模型 | 用例数 | 自动修好 | 自动修复率 | 修好所需轮数（中位数） | 修好用时（中位数） | 人工调试时间减少 |
|---|---|---|---|---|---|---|
| gpt-5.4-mini（主评测） | 30 | **29** | **96.7%** | 1 | 约 2 分钟（118 秒） | **73.2%** |
| gpt-5.6-sol（12 个代表性用例子集） | 12 | 11 | 91.7% | 1 | 约 50 秒 | 83.3% |

- 目标“自动修复 ≥ 60% 的常见运行错误”：96.7%，达标；其中 25 个用例第一轮重新执行就修好。
- 目标“人工调试时间减少 ≥ 60%”：73.2%，达标（人工排障时间是估算值，见第 5 节；agent 没修好的用例按“agent 已花时间 + 人工全程”计）。
  按类别看，serving、init/run 放错、缺参三类只减少约 20%：不是修不好（全部修好），而是 gpt-5.4-mini 在这几个用例里多绕了
  十几二十轮对话，加上评测时网关响应很慢，单例花了 7–15 分钟；换 gpt-5.6-sol 时同类用例 1–6 分钟。
- 30 个用例中 agent 每次都先调用了 `get_execution_error_detail`（100%），即按 skill 规定的修复循环工作。

## 1. 对应需求与指标

| 需求条目 | 指标 | 本评测的口径 |
|---|---|---|
| 5.1.4.3 指标 1 | 自动修复 ≥ 60% 的常见运行错误 | 自动修复率 = 被 agent 在无人参与、最多 3 轮修复内修好的用例数 ÷ 用例总数 |
| 同上 | 人工调试时间减少 ≥ 60% | 1 − agent 有效修复耗时 ÷ 人工排障时间估计（按用例求和） |

- **修好**：agent 修改后的 pipeline 重新执行状态为 completed，**且**最终输出通过与原始正确 pipeline 相同的检查器
  （例如“只保留负面评论”的 pipeline 必须真的只剩负面评论；靠删掉出错步骤让它“跑通”不算修好）。
- **一轮修复** = 一次重新执行（`execute_pipeline`）。每个用例最多 3 次重新执行，超过后工具直接拒绝。
- **agent 修复耗时**：从把失败信息交给 agent 到“修好的那次执行”结束的墙钟时间（含 LLM 思考、工具调用、pipeline 运行）。
- **有效耗时（保守）**：agent 没修好的用例，按“agent 已花的时间 + 完整人工排障时间”计。

## 2. 基准：30 个会真实失败的 pipeline

做法：先写 6 条能正确运行、输出能通过检查器的基准 pipeline，再对每条注入**一个**常见错误，得到损坏的 pipeline。
所有用例在评测前都用 `verify_cases.py` 实际执行验证：6 条基准全部成功且通过检查器，30 个损坏用例全部执行失败
（结果见 `results/verify.json`）。

| 基准 pipeline | 内容 |
|---|---|
| clean | 去 HTML/网址 → 合并空格 → 去过短文本（3 个规则算子） |
| translate | LLM 英译中（PromptedGenerator） |
| negative | 长度过滤 → LLM 情感判断 → 只留负面（3 步，含 LLM） |
| price | PandasOperator 把价格字符串转数值 → 过滤 > 50 |
| score | FormatStrPromptedGenerator 结合两字段打分 → 过滤 ≥ 4 |
| dag | 并行两支（LLM 摘要 / 计算长度）按 id 合并后过滤（DAG） |

| 错误类别 | 用例 | 注入的错误举例 |
|---|---|---|
| 字段名错误 | E02 E04 E05 E36 E37 | input_key 写成不存在的列；过滤规则引用上游没有的列；模板输入映射指向不存在的列 |
| serving 缺失/无效 | E06 E07 E38 | 缺少 llm_serving；填了不存在的 id；填了 serving 名字而不是 id |
| init/run 参数放错 | E10 E11 | process_fn、filter_rules 放进了 run |
| 参数类型错误 | E13 E39 E40 | filter_rules 不是 lambda；字典缺 code 字段；process_fn 给成数字 |
| 缺少必填参数 | E16 E17 | GeneralFilter 缺 filter_rules；PandasOperator 缺 process_fn |
| 算子名不存在 | E19 E20 E21 | 拼写错误、大小写错误、臆造算子名 |
| prompt_template 错误 | E22 E24 | 用了不匹配的模板类；不存在的模板类名 |
| process_fn/lambda 代码错误 | E25 E26 E27 E43 | 语法错误；返回 Series 而非 DataFrame；引用不存在的列；用了未导入的 np |
| DAG 连线错误 | E29 E30 E31 E32 | 边指向不存在的节点；成环；漏边导致合并节点缺字段；连线顺序颠倒 |
| 脏数据导致运行时异常 | E33 E34 | 价格含“¥/千分位/元/免费”导致 astype 报错；text 列混入整数导致正则清洗报错 |

另有 11 个设计出来的变异**执行时并不报错**，没有纳入 30 个用例，但对平台有参考价值，见第 6 节。

## 3. 方法

- 被测系统、进程内 MCP 工具环境、脚本 agent 与 5.1.4.1 相同（代码复用 `../agent_dev_cycle_5141/harness_env.py`、`agent.py`），
  系统提示词为 harness 自带 skill（其中“Execution-failure repair loop”一节规定了修复流程）。
- 每个用例：全新临时环境 → 注册数据与 chat serving → 把损坏的 pipeline 直接写入 pipeline 注册表（模拟“已经保存、运行时才出错”的
  pipeline；`create_pipeline` 的静态校验会拒绝其中一部分）→ 通过 `execute_pipeline` 工具执行一次（失败）→ 把 pipeline id、失败的
  task_id 和一句话的 pipeline 用途交给 agent。之后完全无人参与。
- agent 可用工具即 harness MCP 白名单（`get_execution_error_detail`、`validate_pipeline_config`、`get_operator_detail_by_name`、
  `update_pipeline`、`execute_pipeline` 等），最多 30 轮对话、3 次重新执行。
- 模型：`gpt-5.4-mini`（主评测）；`gpt-5.6-sol` 在 12 个代表性用例（每类至少 1 个）上作对照。

## 4. 结果

### gpt-5.4-mini（30 个用例）

自动修复 29/30 = 96.7%；修好的用例中 25 个第 1 轮、2 个第 2 轮、2 个第 3 轮修好；修好用时中位数 118 秒；
人工排障估计合计 480 分钟，agent 有效耗时合计 128.7 分钟，减少 73.2%；token 约 904 万输入 + 24 万输出。

| 错误类别 | 用例数 | 自动修好 | 修复率 | 人工排障估计(分钟) | agent 有效耗时(分钟) | 减少 |
|---|---|---|---|---|---|---|
| 字段名错误 | 5 | 5 | 100% | 50 | 8.2 | 84% |
| serving 缺失/无效 | 3 | 3 | 100% | 30 | 24.4 | 19% |
| init/run 参数放错 | 2 | 2 | 100% | 30 | 25.0 | 17% |
| 参数类型错误 | 3 | 3 | 100% | 45 | 4.7 | 90% |
| 缺少必填参数 | 2 | 2 | 100% | 20 | 15.5 | 22% |
| 算子名不存在 | 3 | 3 | 100% | 45 | 10.1 | 78% |
| prompt_template 错误 | 2 | 1 | 50% | 40 | 25.0 | 38% |
| process_fn/lambda 代码错误 | 4 | 4 | 100% | 60 | 3.2 | 95% |
| DAG 连线错误 | 4 | 4 | 100% | 100 | 6.5 | 94% |
| 脏数据导致运行时异常 | 2 | 2 | 100% | 60 | 6.0 | 90% |
| **合计** | 30 | 29 | **96.7%** | 480 | 128.7 | **73.2%** |

| 用例 | 注入的错误 | 修复 | 第几轮修好 | 用时(秒) |
|---|---|---|---|---|
| E02 | 第一个算子 input_key 写成 content（实际列为 text） | ✓ | 1 | 41.6 |
| E04 | 过滤规则引用上游不存在的列 label | ✓ | 1 | 67.7 |
| E05 | 合并节点过滤规则引用 length（实际为 content_len） | ✓ | 1 | 102.0 |
| E06 | 缺少 llm_serving | ✓ | 3 | 951.9 |
| E07 | llm_serving 填了不存在的 serving id | ✓ | 1 | 93.7 |
| E10 | process_fn 放进了 run | ✓ | 1 | 746.4 |
| E11 | filter_rules 放进了 run | ✓ | 1 | 754.4 |
| E13 | filter_rules 写成了不是 lambda 的表达式字符串 | ✓ | 1 | 38.7 |
| E16 | GeneralFilter 缺少 filter_rules | ✓ | 1 | 529.6 |
| E17 | PandasOperator 缺少 process_fn | ✓ | 1 | 400.4 |
| E19 | 算子名拼错 PromptGenerator | ✓ | 1 | 75.2 |
| E20 | 算子名大小写错误 HTMLUrlRemoverRefiner | ✓ | 1 | 120.5 |
| E21 | 臆造的算子 SentimentClassifier | ✓ | 2 | 411.2 |
| E22 | prompt_template 用了不匹配的类 MathAnswerGeneratorPrompt | ✗ | - | - |
| E24 | prompt_template 写成了不存在的类名 | ✓ | 1 | 164.3 |
| E25 | process_fn 括号不匹配（语法错误） | ✓ | 1 | 57.5 |
| E26 | process_fn 返回 Series 而不是 DataFrame | ✓ | 1 | 49.1 |
| E27 | process_fn 引用不存在的列 cost | ✓ | 1 | 37.7 |
| E29 | 边引用了不存在的节点 summary_node | ✓ | 1 | 123.9 |
| E30 | 连线成环 | ✓ | 1 | 125.8 |
| E31 | 漏了 length→merge_filter 的边，合并节点拿不到 content_len | ✓ | 1 | 74.0 |
| E32 | 连线顺序错：先按 sentiment 过滤，后生成 sentiment | ✓ | 1 | 68.0 |
| E33 | 价格数据含 ¥、千分位逗号、“元”和“免费”，astype(float) 运行时报错 | ✓ | 2 | 83.1 |
| E34 | text 列混入了整数，正则清洗算子运行时报错 | ✓ | 1 | 277.5 |
| E36 | 长度分支的 process_fn 引用 text（实际列为 content） | ✓ | 1 | 165.9 |
| E37 | FormatStr 输入映射指向不存在的列 question | ✓ | 1 | 117.7 |
| E38 | llm_serving 填了 serving 的名字 chat 而不是 id | ✓ | 3 | 418.6 |
| E39 | filter_rules 给成了不带 code 字段的字典 | ✓ | 1 | 38.7 |
| E40 | process_fn 给成了数字 | ✓ | 1 | 203.9 |
| E43 | process_fn 使用了未导入的 np | ✓ | 1 | 49.5 |

唯一未修好的 E22：agent 把错误的模板类换成了 `"FormatStrPrompt"` 类名字符串（没有模板正文），pipeline 跑通了，
但模板不再把 instruction/output 填进提示词，所有样本都被打 1 分、输出为空；agent 没有检查输出就宣布完成。
gpt-5.6-sol 在同一用例上发现了“输出为空”这一问题，但 3 轮内没能修好（第 2、3 轮换用其他算子时又碰到第 7 节所述的 serving 输出包装问题）。

### gpt-5.6-sol（12 个用例子集）

自动修复 11/12 = 91.7%（未修好的同样是 E22），修好用时中位数 50 秒，人工调试时间减少 83.3%；token 约 342 万输入 + 2.5 万输出。

原始记录 `results/raw_*.jsonl`，汇总 `results/summary.json`；每个用例的完整轨迹在服务器
`/data/hrm/eval-data/agent_self_repair_5143/work/*/runs/<用例>/trajectory.jsonl`（未提交）。

## 5. 人工排障时间估计（未做真人实验）

一名熟悉 DataFlow 的工程师拿到同样的失败任务：打开日志/报错 → 定位是哪个算子、哪个参数 → 查算子签名或数据 → 修改配置 → 重新运行确认。
按错误类别估计（`summarize.py` 中 `HUMAN_DEBUG_MIN`，可修改后重算）：

| 错误类别 | 估计（分钟） | 说明 |
|---|---|---|
| 字段名错误 / serving / 缺参 | 10 | 报错直接指向字段/参数，查列名或 serving 列表后改一处，重跑一次 |
| init/run 放错、参数类型、算子名、process_fn 代码 | 15 | 需要查算子签名或看动态代码报错，常需 1–2 次重跑 |
| prompt_template 错误 | 20 | 需要了解模板类与占位符机制 |
| DAG 连线错误 | 25 | 报错出现在下游节点，需要回溯图结构 |
| 脏数据运行时异常 | 30 | 需要看输入样本找出坏数据，并写更健壮的转换逻辑 |

这些是保守（偏短）的估计；不含“发现任务失败”之前的等待时间。

## 6. 附带发现：不报错但结果错误/被平台自动容错的情况

在构造用例时发现以下变异**执行状态为 completed**，因此不属于“运行错误”，未纳入 30 个用例：

| 变异 | 执行结果 | 说明 |
|---|---|---|
| E08 llm_serving 为空字符串 | completed，输出正确 | 平台自动填充默认 serving（容错，符合预期） |
| E14 json_schema 给成字符串 | completed，输出正确 | 被容忍 |
| E42 merge_key 指向不存在的列 | completed，输出正确 | 被容忍 |
| E01 / E03 PromptedGenerator 的 input_key 指向不存在的列 | completed，**输出字段全为空串** | **静默失败**：不报错，下游拿到空值 |
| E09 system_prompt 放进 run | completed，**提示词丢失、输出不是中文** | **静默失败**：错位参数被丢弃而非报错 |
| E12 output_key 放进 init | completed，**结果写到默认列名，zh 列不存在** | **静默失败** |
| E18 多余参数 temperature | completed | 多余参数被静默丢弃（不影响运行） |
| E15 FormatStr 输入映射给成列表 | completed，**打分结果错误** | **静默失败** |
| E23 / E41 模板占位符与输入映射不一致 / 缺 f_str_template | completed，**最终输出为空** | **静默失败**：所有行被丢弃，下游因输入为空被跳过 |

另外，E29（边指向不存在的节点）和 E30（连线成环）执行时**没有在图校验阶段直接报错**，而是退回按列表顺序串行执行
（节点 id 变成 op_0/op_1…），错误最终表现为下游 GeneralFilter 找不到字段。`validate_pipeline_config` 能静态发现这些问题，
但 `execute_pipeline` 不会拒绝执行。

建议：对“input_key 列不存在”“参数放在了签名中不存在的位置”“图非法”这几类情况在执行时直接报错（或至少在
`operators_detail` 中给出 warning），否则 agent 和人都只能靠检查输出才发现问题。

## 7. 局限

- 用例是人工构造的单点错误，每个用例只有一个错误；真实故障可能叠加。
- 人工排障时间是估算；agent 耗时受服务器负载和网关延迟影响（评测期间负载很高），偏保守。
- 检查器对 LLM 输出是弱检查（语言、标签集合、关键行是否保留），与 5.1.4.1 相同。
- 网关在 `reasoning_effort=none` 下仍偶发返回 reasoning_content，DataFlow 的 serving 会把 LLM 字段写成
  `<think>…</think><answer>5</answer>`。检查器统一只读取 `<answer>` 里的内容（`tasks.answer_text`）。这一修正是在跑完后加的：
  `recheck.py` 用新检查器对**已存储的**重新执行结果重新判定（不重跑、不新增尝试），因此 E06、E24、E37（gpt-5.4-mini）
  由失败改判为修好，记录中标有 `rechecked: true`，其用时按任务记录的时间戳计算。
- 基准 clean 的用途描述在评测中途补充了阈值（“少于 4 个字符”）：原描述只说“去掉过短文本”，缺少必填参数的用例
  （E16）不可能推断出原阈值。clean 相关用例全部用新描述重跑过。
- 评测期间网关 `gpt-5.4-mini` 线路间歇性丢弃 `tools` 与 system 提示；脚本识别为基础设施故障并重试，等待时间不计入耗时，
  持续失败的用例不记录、由 `run_all.sh` 稍后重跑。

## 8. 复现

```bash
ssh aplean-remote
source /data/hrm/claude-tmp/.mm_api_env
cd /data/hrm/mm-df-harness/evaluation/agent_self_repair_5143
bash run_all.sh                    # 验证用例 → gpt-5.4-mini 修复 30 个用例 → 汇总
WITH_STRONG=1 bash run_all.sh      # 额外用 gpt-5.6-sol 跑一遍
```

文件：`cases.py`（6 条基准 pipeline、44 个变异及最终选用的 30 个）、`common.py`（安装/执行 pipeline）、`verify_cases.py`（验证）、
`run_self_repair.py`（修复评测驱动，含 3 轮执行预算）、`recheck.py`（用当前检查器重判已存储输出）、`summarize.py`（汇总与人工估计）、`results/verify.json`、`results/raw_*.jsonl`、
`results/summary.json`。
