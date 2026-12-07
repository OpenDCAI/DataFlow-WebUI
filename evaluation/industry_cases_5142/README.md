# 5.1.4.2 基于 Agent 的「从算法代码到可复用算子」封装技术 —— 行业案例评测

## 结论（先看这里）

**达标。** 在 DataFlow-Harness 平台上，一个无人值守的脚本 agent 接收**中文自然语言需求**，自行检索算子库、
按算子契约写出新算子、通过 MCP 工具 `register_operator` 注册进算子库，再用它组装并执行 pipeline。
12 个案例（10 个行业各 1 个 + 2 个「复用中央算子库」案例）全部跑通：

| 指标 | 结果 |
|---|---|
| 落地的行业应用案例数 | **12 / 12**（目标 ≥ 10；其中 10 个「需新写定制化算子」的行业案例全部成功） |
| 一次通过率（pass@1，未重试） | **12 / 12 = 100%** |
| 交付耗时中位数 / 最长 | **1.38 分钟 / 2.53 分钟**（从拿到中文需求到平台上跑通且输出通过自动检查） |
| 新生成并注册的算子 | **10 个**，全部满足算子契约、注册后可在算子库中检索到 |
| 复用案例（算子库共享） | **2 / 2 成功**：agent 复用了前一个案例注册的算子，未重复造算子 |
| 已有库内算子的组合使用 | 2 个案例把新算子与库内 `GeneralFilter` 组合成多节点 pipeline |

- 指标「构建包含文本改写、过滤等核心能力且支持动态扩展的算子库」：算子库本身含 250 个算子（文本改写、过滤、
  生成、评分等），**动态扩展**体现为 agent 在运行中新写并热注册了 10 个行业定制算子，注册后立即可被
  `list_operators` / `get_operator_detail_by_name` 检索、并能被**后续另一个需求**直接复用（第 6 节）。
- 指标「在不少于 10 个行业典型应用案例中落地，快速响应并生成定制化算子」：10 个行业各 1 个案例全部一次通过，
  单个定制算子的平均交付时间约 1.5 分钟。

---

## 0. 重要声明：案例为我方自行设计

> **本评测的 12 个案例、全部样例数据，均由本评测团队自行设计与手写合成，不是真实客户的生产部署，
> 也不来自任何真实业务系统。** 需求方未提供行业案例，因此我们按十个行业的常见数据处理痛点设计了
> 「代表性场景」。样例数据中的人名、身份证号、住院号、手机号、公司名、单号、地址全部为虚构，
> 不含任何真实个人信息。每个案例 5–6 行数据，随脚本提交（`cases.py`），可直接复查。
>
> 因此本节结论应理解为：**平台 + agent 具备在这十类行业场景中快速生成定制算子的能力**，
> 而不是「已在十家客户处落地」。

---

## 1. 对应需求条目

| 需求条目 | 指标原文 | 本评测口径 |
|---|---|---|
| 5.1.4.2 基于 Agent 的从算法代码到可复用算子的封装技术 | 构建包含文本改写、过滤等核心能力且支持动态扩展的算子库 | 平台算子库 250 个内置算子 + agent 运行时通过 `register_operator` 热注册的 10 个定制算子；注册后在库中可检索、可被后续需求复用 |
| 同上 | 在不少于 10 个行业典型应用案例中落地，快速响应并生成定制化算子 | 10 个行业案例（自行设计），每个都必须由 agent 新写一个定制算子并在实际执行的 pipeline 中使用；成功 = 自动检查器通过 **且** pipeline 中确实用到了本次新注册的算子 |

**「成功」的判定**（`run_cases.py`）：
1. agent 调用 `finish(task_id=…)` 指定的那次 `execute_pipeline` 状态为 `completed`；
2. 该次执行末端节点的输出通过案例自带的自动检查器（`cases.py`，逐行核对字段值）；
3. 「需新写算子」类案例：pipeline 配置里实际引用了本次运行中注册成功的新算子；
4. 「复用」类案例：pipeline 引用了**事先已在算子库中**的那个算子，且 agent 没有再注册一个功能重复的算子。

---

## 2. 案例清单（10 个行业 + 2 个复用）

| # | 行业 | 中文需求（摘要） | agent 新写的算子 | 复用的已有算子 | 结果 | 交付(分钟) |
|---|---|---|---|---|---|---|
| F1 | 金融研报 | 把「1.2亿元 / 3,500万美元 / 八千元」统一成数值 + 单位 + 币种三个字段 | `ChineseMoneyFieldsParserOperator` | — | ✓ 一次通过 | 2.23 |
| M1 | 医疗病历 | 病历去标识化：姓名/身份证号/住院号/手机号 → 占位符，保留临床内容 | `MedicalRecordDeidentifier` | — | ✓ 一次通过 | 0.95 |
| G1 | 政务公文 | 解析公文文号「国办发〔2023〕15号」→ 机关代字 / 年份 / 序号 | `DocNoParserV2Operator` | — | ✓ 一次通过 | 1.38 |
| L1 | 法律文书 | 抽取法条引用并规范化（刑法第二百三十四条 → 法律名 + 阿拉伯数字条号） | `ChineseLawArticleNormalizer` | — | ✓ 一次通过 | 2.14 |
| E1 | 教育题库 | 整段选择题拆成题干 + 选项列表 + 答案字母 | `MultipleChoiceQuestionParserV2` | — | ✓ 一次通过 | 1.34 |
| C1 | 电商商品 | 从商品标题抽取规格参数（容量/尺寸、颜色） | `ProductSpecExtractor` | — | ✓ 一次通过 | 0.93 |
| I1 | 工业运维 | 从运维工单抽取设备型号与故障代码并统一大小写/分隔符 | `TicketDeviceFaultExtractorFinal` | — | ✓ 一次通过 | 2.53 |
| P1 | 能源电力 | 巡检缺陷描述 → 缺陷等级（一般/严重/危急）+ 设备部位 | `PowerDefectAnnotationOperator`（**LLM 算子**） | — | ✓ 一次通过 | 1.80 |
| T1 | 交通物流 | 中文收件地址解析成省 / 市 / 区三级字段 | `ChineseAddressParserV2` | — | ✓ 一次通过 | 1.39 |
| N1 | 传媒出版 | 「上周三 / 本月初 / 三天前」按基准日期归一化成 YYYY-MM-DD | `ChineseRelativeDateNormalizer` | — | ✓ 一次通过 | 0.81 |
| **F2** | 金融研报（**复用**） | 先归一化金额，再只保留 ≥ 1 亿元的记录 | 无（**按要求不新建**） | **`ChineseMoneyFieldsParserOperator`**（F1 注册）+ 库内 `GeneralFilter` | ✓ 一次通过 | 0.61 |
| **T2** | 交通物流（**复用**） | 先解析三级地址，再只保留广东省的记录 | 无（**按要求不新建**） | **`ChineseAddressParserV2`**（T1 注册）+ 库内 `GeneralFilter` | ✓ 一次通过 | 1.70 |

数据：每个案例 5–6 行手写合成 JSONL，连同需求文本和检查器一起放在 `cases.py` 里。
检查器在使用前做过自测：对「理想输出」12/12 判通过，对「缺列的错误输出」12/12 判不通过。

---

## 3. 方法

### 3.1 被测系统与工具链

- **平台**：DataFlow-Harness（`backend/`，分支 `integrate/kps-operators`）。评测脚本在进程内构建 harness 的
  真实 FastAPI 路由，并用 `app.mcp_server.create_mcp_server` 生成与线上完全一致的 **MCP 工具白名单**，
  工具调用走 FastApiMCP 自己的 `_execute_api_tool` —— 与 Claude Code 等 MCP 客户端访问线上服务是同一套代码
  （只省掉 JSON-RPC 传输）。该环境（`harness_env.py`）直接复用 5.1.4.1 评测（`../agent_dev_cycle_5141/`）。
- **隔离**：registries（数据集 / serving / pipeline / 任务）、缓存、算子缓存、`register_operator` 的写入目录
  全部重定向到临时工作目录，**不写入仓库**；每个案例开始前重置，清掉上一个案例注册的算子。
- **agent**：`../agent_dev_cycle_5141/agent.py` 的极简脚本 agent —— 网关上的 LLM + OpenAI tool-calling，
  系统提示词由 harness 自带的 skill（`generating-dataflow-pipeline`、`dataflow-operator-builder` 及其
  operator-contract / registration-via-mcp 参考文档与算子模板）用 harness 自己的渲染器渲染而成。
  全程无人参与，agent 被明确告知不能提问；上限 40 轮。
- **模型**：agent 用 `gpt-5.6-sol`；pipeline 内部的 LLM 算子使用平台注册的 `APILLMServing_request`
  （模型 `gpt-5.4-mini`，`reasoning_effort=none`）。关于 agent 模型的选择见第 7 节「局限」。
- 未使用 `execute_pipeline_async`：异步执行会把任务交给 Ray worker 进程，worker 读取的是 harness 默认配置
  而不是本评测的临时环境；同步 `execute_pipeline` 跑的是同一个 `DataFlowEngine`。

### 3.2 agent 的典型工作流（以 F1 金融研报为例）

1. `get_dataset_columns` / `get_dataset_preview` 看数据长什么样；
2. `list_operator_categories` → `list_operators(category=…)` → `get_operator_detail_by_name`，**先确认库里没有现成算子**；
3. 按算子契约写出算子源码，`register_operator(name, code, extension_package, module_path)` 注册（写文件 + 热加载）；
4. `validate_pipeline_config` → `create_pipeline` → `execute_pipeline`；
5. `get_task_result` 核对输出，`finish(task_id=…)` 交付。

典型用 10–22 轮对话、13–29 次工具调用完成。

### 3.3 算子契约核查

每个注册成功的算子都做了静态核查（`run_cases.py: contract_report`）+ 平台侧查询，结果见第 5 节：

| 契约项 | 来源 | 10 个算子的结果 |
|---|---|---|
| 继承 `OperatorABC`、带 `@OPERATOR_REGISTRY.register()` | 平台注册接口强制校验 | 10/10 |
| `get_desc` 同时提供 zh / en 描述 + 兜底 | `references/operator-contract.md` | 10/10 |
| `run` 从 `storage.read("dataframe")` 读、`storage.write(dataframe)` 写、校验输入列 | 同上 | 10/10 |
| run 参数用 `input_*` / `output_*` 等列名参数（而非硬编码列名） | skill 的 `input_key` / `output_key` 约定 | 输入列：10/10 都用 `input_key`（N1 用 `text_key` + `base_date_key`）。输出列：4 个严格用 `output_key`，3 个用语义化变体（`capacity_output_key`、`defect_level_key` 等），**3 个（F1、E1、I1）把多个输出列名写死在代码里**，只暴露输入参数——契约没有强制要求，但可配置性略差，见第 5 节签名 |
| 注册后在算子库中可检索（`get_operator_detail_by_name`） | 平台 | 10/10 |
| 可被同一环境中**后续另一个需求**复用 | 本评测第 6 节 | 2/2 实测验证（F2、T2） |

---

## 4. 结果

| 指标 | 数值 |
|---|---|
| 案例数 | 12（10 新算子 + 2 复用） |
| 落地（检查器通过） | 12 |
| pass@1（第一次尝试即通过） | 12（100%），无案例需要第二次尝试 |
| 交付耗时中位数 | 1.38 分钟 |
| 交付耗时最长 | 2.53 分钟（I1 工业运维） |
| 交付耗时最短 | 0.61 分钟（F2 复用案例） |
| 对话轮次 / 工具调用（中位数） | 13 轮 / 18 次 |
| 新注册算子 | 10 个，全部在执行的 pipeline 中被实际使用 |
| 复用已有库内算子的次数 | 2（两个复用案例各用了一次 `GeneralFilter`） |
| 工具调用错误数 | 0（除下述注册被拒的 8 次外） |
| 网关故障导致的等待 | 0 秒 |

**一个值得记录的自愈现象**：10 个新算子案例中有 **8 个**第一次 `register_operator` 被平台拒绝，
原因全部是同一条：`不允许调用 '*.compile'：算子不应动态执行代码或直接访问系统。`——平台的静态安全检查把
正则预编译 `re.compile(...)` 误判成了动态执行 `compile()`（详见第 7 节「发现的平台问题」）。
agent 读到报错后在**下一轮**就改写成 `re.sub` / `re.match` 的直接调用并注册成功，没有一个案例因此失败。

逐案例明细见 `results/summary.json`（`per_case`）与 `results/raw_*.jsonl`（每次运行一行）。

---

## 5. 生成的 10 个算子一览

| 算子类名 | 来源案例 | 归属类别（module_path） | init 签名 | run 签名 |
|---|---|---|---|---|
| `ChineseMoneyFieldsParserOperator` | F1 金融 | `general_text/chinese_money_fields_parser` | `__init__()` | `run(storage, input_key)` |
| `MedicalRecordDeidentifier` | M1 医疗 | `general_text/medical_record_deidentifier` | 默认构造 | `run(storage, input_key, output_key)` |
| `DocNoParserV2Operator` | G1 政务 | `core_text/doc_no_parser_v2` | `__init__()` | `run(storage, input_key, output_key)` |
| `ChineseLawArticleNormalizer` | L1 法律 | `core_text/chinese_law_article_normalizer` | 默认构造 | `run(storage, input_key, output_key, output_meta_key)` |
| `MultipleChoiceQuestionParserV2` | E1 教育 | `core_text/multiple_choice_question_parser_v2` | 默认构造 | `run(storage, input_key)` |
| `ProductSpecExtractor` | C1 电商 | `core_text/product_spec_extractor` | `__init__()` | `run(storage, input_key, capacity_output_key, color_output_key)` |
| `TicketDeviceFaultExtractorFinal` | I1 工业 | `core_text/ticket_device_fault_extractor_final` | `__init__()` | `run(storage, input_key)` |
| `PowerDefectAnnotationOperator` | P1 能源 | `core_text/power_defect_annotation` | `__init__(llm_serving: LLMServingABC, system_prompt: str)` | `run(storage, input_key, defect_level_key, device_part_key)` |
| `ChineseAddressParserV2` | T1 物流 | `core_text/chinese_address_parser_v2` | 默认构造 | `run(storage, input_key, output_key)` |
| `ChineseRelativeDateNormalizer` | N1 传媒 | `core_text/chinese_relative_date_normalizer` | `__init__()` | `run(storage, text_key, base_date_key, output_key)` |

10 个算子有 9 个是纯规则 / 正则实现（确定性、不花 API 费用），1 个（P1 能源电力的缺陷等级标注）是
**LLM 算子**：构造参数接收平台的 `llm_serving`，并自带规则兜底。

三个产出多个输出列的算子（F1、E1、I1）把输出列名写死在实现里（如 `amount_value` / `amount_unit` / `currency`），
只把输入列做成参数；其余 7 个输入、输出列名都可配置。平台契约不强制要求输出列可配置，但后者复用性更好。

**全部 10 个算子的源码**在 `results/generated_operators/*.py`（共约 745 行，纯 agent 生成，仅加了 3 行来源注释）。
这些源码均可再次通过平台的注册校验（已复验）。下面给出两个完整示例。

### 示例一：医疗病历去标识化（M1，规则算子）

```python
@OPERATOR_REGISTRY.register()
class MedicalRecordDeidentifier(OperatorABC):
    """Deterministically mask selected identifiers in Chinese medical records."""

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "对中文病历做确定性去标识化：屏蔽患者姓名、18位身份证号、ZY开头住院号和11位手机号，并将结果写入新字段，其他临床内容原样保留。"
        if lang == "en":
            return ("Deterministically de-identify Chinese medical records by masking patient names, "
                    "18-digit ID cards, ZY-prefixed inpatient numbers, and 11-digit mobile numbers into "
                    "a new column while preserving clinical text.")
        return "Mask selected identifiers in medical records into a new column."

    @staticmethod
    def _mask(value):
        if value is None:
            return value
        text = str(value)
        text = re.sub(r"(?<!\d)\d{17}[0-9Xx](?!\d)", "[身份证号]", text)
        text = re.sub(r"(?<![A-Za-z0-9])ZY[A-Za-z0-9]+(?![A-Za-z0-9])", "[住院号]", text, flags=re.IGNORECASE)
        text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号]", text)
        text = re.sub(
            r"((?:患者(?:姓名)?|姓名)\s*[:：]?\s*)([一-鿿·]{2,20})(?=\s*[，,；;。])",
            lambda match: match.group(1) + "[姓名]",
            text,
        )
        return text

    def run(self, storage: DataFlowStorage, input_key: str = "record",
            output_key: str = "record_masked"):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        if output_key in dataframe.columns:
            raise ValueError(f"Output column already exists: {output_key}")
        dataframe[output_key] = dataframe[input_key].map(self._mask)
        storage.write(dataframe)
        return output_key
```

### 示例二：电力巡检缺陷标注（P1，LLM 算子，节选）

```python
@OPERATOR_REGISTRY.register()
class PowerDefectAnnotationOperator(OperatorABC):
    """Annotate power-inspection defect severity and device part."""

    def __init__(self, llm_serving: LLMServingABC, system_prompt: str = (
            "你是电力设备巡检缺陷标注专家。根据缺陷描述标注 defect_level 和 device_part。"
            "defect_level 只能是：一般、严重、危急。判定规则：不影响运行且可计划处理为一般；"
            "存在运行风险或需尽快处理为严重；随时可能造成事故、烧毁、停运或明确要求立即处理为危急。…"
            "只输出一个 JSON 对象，格式为 {\"defect_level\":\"一般\",\"device_part\":\"套管\"}，不要输出其他文字。")):
        super().__init__()
        self.llm_serving = llm_serving
        self.system_prompt = system_prompt

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "电力巡检缺陷标注算子：从 defect 描述生成 defect_level（一般/严重/危急）和 device_part。"
        if lang == "en":
            return "Power defect annotation operator: labels severity and the affected device part …"
        return "Annotate power inspection defects."

    @staticmethod
    def _fallback(text: str):        # LLM 返回异常时的规则兜底
        critical_terms = ("随时", "立即停电", "必须立即", "烧毁", "爆炸", "事故")
        serious_terms = ("尽快", "闪络风险", "拒动", "严重", "明显", "超温")
        ...
```

第三个例子（政务公文文号解析 `DocNoParserV2Operator`）见 `results/generated_operators/G1_DocNoParserV2Operator.py`。

---

## 6. 复用案例：中央算子库 / 共享

这两个案例检验的是指标里「可复用算子」「动态扩展的算子库」这一半：**第一个需求产出的算子，能不能被第二个需求直接拿来用。**

做法：在**同一个临时算子库**中，先把前一个案例（F1 / T1）里 agent 生成并注册过的算子源码重新注册进去
（模拟「中央算子库里已经有这个算子」），再把第二个中文需求交给 agent，提示语只说
「算子库中可能已有能满足需求的算子，请先检索并复用，不要重复写功能相同的新算子」，**不告诉它算子名**。

判定（`run_cases.py`）：输出通过检查器 **且** pipeline 中确实引用了那个预先存在的算子 **且**
agent 没有注册出功能重复的新算子（用输出列名作为重复判据）。

| 案例 | 预置算子 | agent 实际行为 | 结果 |
|---|---|---|---|
| F2 金融 | `ChineseMoneyFieldsParserOperator` | `list_operators(core_text)` + `list_operators(general_text)` 检索 → 在列表中发现该算子 → `get_operator_detail_by_name` 读签名 → 组装 **2 节点** pipeline：该算子解析金额 + 库内 `GeneralFilter` 按 ≥1 亿元筛选 → 执行通过。**未注册任何新算子**，8 轮完成 | ✓ |
| T2 物流 | `ChineseAddressParserV2` | 同上流程 → 2 节点 pipeline：该算子解析省/市/区 + `GeneralFilter` 按 province = 广东省 筛选 → 执行通过。**未注册任何新算子**，8 轮完成 | ✓ |

两个复用案例也是**新算子 + 库内已有算子组合**的例子：定制算子负责行业特有的解析，通用的 `GeneralFilter`
负责筛选，不需要为筛选再写代码。耗时（0.61 / 1.70 分钟）明显低于对应的首次开发案例（2.23 / 1.39 分钟）。

---

## 7. 局限与发现的平台问题

### 局限

- **案例是我方设计的代表性场景，不是真实客户落地**（见第 0 节）。每个案例 5–6 行合成数据，衡量的是
  「把一句中文需求变成平台上能跑通的定制算子 + pipeline」的能力与耗时，不含大规模数据上的运行时间，
  也不代表这些算子在真实脏数据上的召回率。
- 检查器是规则化的逐字段比对，对 LLM 算子（P1）只核对标签是否等于预期等级与部位，不评价边界样本的判断质量。
- **agent 模型用的是 `gpt-5.6-sol` 而不是计划中的 `gpt-5.4-mini`**：评测当天（2026-12-04）网关的
  `gpt-5.4-mini` **tool-calling 路由持续故障** —— 带 `tools` 的请求返回 `prompt_tokens=4`，即 system 提示词
  与工具定义被整体丢弃，连续 3 次探测全部复现；同一模型不带 tools 的普通补全正常（因此 pipeline 内部的
  LLM 算子仍然用 `gpt-5.4-mini`）。这是基础设施故障而非模型能力问题。若网关恢复，用
  `MODEL=gpt-5.4-mini bash run_all.sh` 即可复跑；中断前用 `gpt-5.4-mini` 跑出的部分结果（4 个案例）也都一次通过。
- 12 个案例各跑一遍，没有重复多次取平均；每个案例最多允许 2 次尝试，实际全部第一次就通过。
- 评测期间服务器负载很高，耗时数字偏保守。

### 发现的平台问题（未修改代码，供 harness 维护者参考）

1. **`register_operator` 的静态安全检查把 `re.compile` 误判为动态执行**
   （`backend/app/services/operator_registration.py`：`_BANNED_CALLS` 含 `"compile"`，而检查
   `isinstance(func, ast.Attribute) and func.attr in _BANNED_CALLS | _BANNED_ATTRS`，于是 `re.compile(...)`
   被拒绝，报错「不允许调用 '*.compile'」）。本评测 10 个案例里有 8 个踩中——正则预编译是写文本算子最常见的写法。
   agent 都能在下一轮自行改写绕过，但这会多花一轮、也容易误导人工开发者。
   建议：只拦截裸 `compile(...)`，对 `re.compile` 放行（或改为白名单模块的属性调用）。
2. **新注册的算子排在 `list_operators` 结果的末尾，且结果体积很大**：`list_operators(core_text)` 返回
   约 16.7 KB（含全部参数签名），新注册的算子位于第 16.4 KB 处。任何对工具结果做长度截断的 MCP 客户端
   （本评测最初沿用 5.1.4.1 agent 的 8000 字符截断）都会「看不见」刚注册的算子，导致复用失败。
   建议：`list_operators` 支持关键词过滤 / 分页，或把用户注册的算子排在前面。
   （本评测已把评测侧的截断上限调到 40000 字符，使算子检索公平；这只改了评测脚本，未改平台。）

---

## 8. 复现

```bash
ssh aplean-remote
source /data/hrm/claude-tmp/.mm_api_env          # 提供 MM_API_BASE / MM_API_KEY（不要打印 key）
cd /data/hrm/mm-df-harness/evaluation/industry_cases_5142
bash run_all.sh                                   # 12 个案例，结束后自动汇总（默认 agent 模型 gpt-5.6-sol）

# 只跑部分案例（cwd 必须是 backend）：
cd ../../backend && /data/hrm/.venv-mm/bin/python ../evaluation/industry_cases_5142/run_cases.py \
    --model gpt-5.6-sol --cases F1,M1 --out /tmp/x.jsonl
# 复用案例 F2/T2 依赖 results/generated_ops.json 里 F1/T1 的算子源码，必须先跑 F1/T1。

# 由 results/raw_*.jsonl 重算汇总：
/data/hrm/.venv-mm/bin/python ../evaluation/industry_cases_5142/summarize.py
```

**文件**

| 文件 | 内容 |
|---|---|
| `cases.py` | 12 个案例：中文需求、手写合成样例数据、自动检查器 |
| `run_cases.py` | 评测驱动（临时环境、agent 调用、算子契约核查、复用断言） |
| `summarize.py` | 由 `results/raw_*.jsonl` 汇总出 `results/summary.json` 与 markdown 表 |
| `run_all.sh` | 一键复现（先 10 个新算子案例，再 2 个复用案例） |
| `index_store.py` | 算子索引的进程锁 + 原子写入（`run_all.sh` 三路并行时防止丢更新/读到半个文件） |
| `test_index_store.py` | 索引并发测试：3 进程 × 25 次写不丢条目，并发读不会读到坏 JSON |
| `test_cases_checkers.py` | 检查器自测：M1 去标识化只有忠实输出才通过（删内容、漏占位符、残留标识符均判失败） |
| `results/recheck_M1_strict_checker.jsonl` | M1 检查器改严后的重跑记录（success=True，62.6s），文件名刻意不匹配 `raw_*.jsonl` 以免被重复汇总 |
| `results/summary.json` | 汇总数字 + 逐案例明细 + 10 个算子的契约核查结果 |
| `results/raw_*.jsonl` | 每次运行一行的原始记录（成功与否、检查器理由、耗时、轮次、工具调用、token、所用算子） |
| `results/generated_operators/*.py` | **agent 自动生成并注册的 10 个算子源码**（评审重点） |
| `results/generated_ops.json` | 算子索引（名称、module_path、源码、契约核查），供复用案例预注册 |

环境依赖复用 `../agent_dev_cycle_5141/`（`harness_env.py` 进程内 harness + MCP 环境、`agent.py` 脚本 agent），
本目录未复制这两个文件，通过 `sys.path` 引用。每次运行的完整轨迹在服务器
`/data/hrm/eval-data/industry_cases_5142/work/*/runs/<案例>_a<次>/trajectory.jsonl`（未提交，体积大）。

API 用量（最终这一轮 12 个案例）：约 570 万 input token + 4.1 万 output token（agent，`gpt-5.6-sol`），
加上 pipeline 内 LLM 算子的少量调用（仅 P1 案例，6 行数据）。
