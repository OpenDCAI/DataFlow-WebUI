# 需求清单 ↔ 实现对照（fgw 语料技术攻关及功能清单 0817）

本文把需求表 8 行逐条对到 harness（本仓库）和多模态算子仓
（DataFlow-KPS-2026）中的实现，并列出尚未覆盖的部分和待定口径。
验收指标的测试方案、benchmark 定义和第三方测评不在本文范围内。

接入方式：在 harness 的 Python 环境中以 editable 方式安装 KPS 算子仓
（`pip install -e <DataFlow-KPS-2026>`，或 `uv pip install -e`）。
启动时 `dataflow_setup.sync_new_api_pipelines` 会把算子仓新增的示例
pipeline 复制到 `data/dataflow_core/api_pipelines/`，它们随后作为模板出现在画布中。

## 5.1.1.1.4 跨模态数据对齐与融合

| 能力 | 实现 |
|---|---|
| 图 / 文 / 视频统一向量 | `MultimodalEmbeddingGenerator` + `APIMultimodalEmbeddingServing`（jina / dashscope / vllm 协议；无原生视频支持时抽帧后均值池化） |
| 清洗未对齐的图文、视文对 | `CrossModalSimilarityFilter`（余弦相似度低于阈值的行被剔除） |
| 图文匹配 Recall@1、视频检索 Recall@10 | `CrossModalRetrievalEvaluator`（逐行排名 + 汇总 JSON；支持一图多描述分组，可评测双向检索） |
| 多分支融合 | harness DAG 的 merge 节点：按 `id` 键或行序对齐，列名冲突时自动重命名 |
| 示例 | 模板 Cross Modal Retrieval Pipeline |

未覆盖 / 待定：Recall 和语音错误率的达标依赖所选模型与 benchmark，“主流 benchmark”的定义待讨论；“长链融合相对单模态提升 ≥5%”需要训练或评测实验来支撑。

## 5.1.4.1 自然语言 → 算法代码

harness 的 skills（`generating-dataflow-pipeline`、`dataflow-operator-builder`），
加上 MCP 工具和算子库。这部分能力在多模态改造前已具备，本轮未改动。
待定：开发周期缩短 60% 的测试方案。

## 5.1.4.2 算法代码 → 可复用算子

`register_operator` MCP 工具（持久化 manifest，并对 Ray worker 热加载）以及
`dataflow-operator-builder` skill。多模态算子约定见
`skills/canonical/dataflow-operator-builder/references/multimodal-contract.md`。
10 个行业案例由库帕思提供。

## 5.1.4.3 自驱动调试与自愈

`get_execution_error_detail` MCP 工具（返回失败节点、输入样本、报错信息）
以及 skill 中的执行失败修复循环；每个节点的 `conversion_rate` 记录在 `operators_detail`
（口径见 `conversion-retention-rules.md`）。
待定：“低质量数据转化率 ≥85%、高质量语料留存率 ≥90%”放在本行的含义及其测试方法。

## 5.1.5.1 自然语言生成视觉内容

| 能力 | 算子 |
|---|---|
| 文生图（技能路由 / 分解-验证迭代） | `SkillRouteImageGenerator`、`DecomposeVerifyImageGenerator` |
| 文生视频 | `SkillRouteVideoGenerator`、`DecomposeSynthesizeVideoGenerator` |
| 产物校验 | `GeneratedArtifactFilter` |
| 图文一致性评估 | `ImageMatchEvaluator`（VLM 判定）、`CrossModalSimilarityFilter`（向量相似度） |
| 模板 | Agent Image / Video Generation Pipeline |

## 5.1.5.2 图像 / 视频 → 文本

| 能力 | 算子 |
|---|---|
| 图像 VQA | `PromptedVQAGenerator` |
| 中文视觉 CoT 数据链 | `ImageQAQualityFilter` → `ChineseImageQARefiner` → `VisualCoTDifficultyFilter` → `VisualCoTTaskGenerator`，以及 `VisualCoTCandidateEvaluator` |
| 模板 | Chinese Visual Cot Pipeline |

视频理解：`VideoCaptionGenerator`（视频描述，按时间顺序）、`VideoQAGenerator`（视频问答）。
默认均匀抽帧后发一次多图 VLM 请求；可选原生 `video_url` 输入。

## 5.1.5.3 音频 ↔ 文本

| 能力 | 算子 |
|---|---|
| 语音转写（含切分、VAD、声音事件、说话人、强制对齐） | `SpeechInputPreparer`、`SpeechSegmentGenerator`、`Speech2TextGenerator`、`SoundEventDetectionGenerator`、`SpeakerDiarizationGenerator`、`SpeechForcedAlignmentGenerator`、`SpeechTimelineMapper` |
| 顺滑 | `TranscriptSmoothingRefiner` |
| 中英翻译（文本 / 语音记录） | `TranslationGenerator`、`SpeechTranslationGenerator`、`TranslationQualityEvaluator` |
| 语音合成 | `TTSGenerator`、`AudioFormatNormalizer`、`AudioMetadataEvaluator` |
| 质量与 CER/WER | `ASRQualityEvaluator`、`BenchmarkErrorRateEvaluator` |
| 语音 RAG | `TranscriptChunkGenerator`、`SpeechRAGDocumentGenerator`、`SpeechRAGAnswerGenerator` |
| 模板 | Core Speech ASR Generate / Benchmark / TTS / RAG Build / RAG Query |

待定：方言识别的覆盖范围取决于所接 ASR 模型；CER 测试集需自定义。

## 5.1.5.4 算子驱动的长链编排

harness 的 DAG 编排：多分支、merge、逐节点存储、节点级媒体预览，以及转化率 / 留存率记录。
上面各模态的算子都可以在画布中串并联。需求表中举例的“视频转文本 → 摘要 → 生图”
链路受 5.1.5.2 的视频缺口影响，暂时无法搭建。

## 指标评测

各需求指标的评测结果汇总在 [`evaluation/README.md`](../../evaluation/README.md)，每项都有独立目录，包含 README、脚本和结果。
本轮未达标或仅部分达标的有两项：
- 视频检索 R@10 ≥92% 只在视频→文本口径下达标；
- 生成质量在 n-gram 指标（CIDEr、BLEU）上没有胜过 BLIP。

5.1.5.2 的视频理解缺口已由 `VideoCaptionGenerator` / `VideoQAGenerator` 补上。

## 真实 API 跑通情况（2026-12-02）

用一个 OpenAI 兼容网关（`gpt-image-2`、`doubao-seedance-2-5`、`gpt-4o-mini-transcribe`、
`zcloud-voice-mini-tts`、`gpt-5.4-mini` / `gemini-3.5-flash` VLM）逐条跑 harness DAG：

| 链路 | 结果 | 备注 |
|---|---|---|
| 文生图 → 产物过滤 → 图文一致性评估 / VQA 描述 | 通过（sync 与 worker 两种执行器） | 空 prompt 行被产物过滤剔除，空输入节点现在记为 skipped |
| 图注 → 检索清洗 → 图文/图搜文 Recall@K | 通过 | 人工混入的 2 条错配对被剔除；小样本，指标只证明链路正确 |
| 文本 → TTS → 音频元数据 → ASR → 中译英 | 通过 | |
| 录音 → 预处理 → 切分 → ASR → 记录级翻译 → 顺滑 | 通过 | 使用 webrtc VAD；silero 未安装 |
| 中文视觉 CoT 四步 | 见运行记录 | 需要 VLM serving；聊天模型会因缺少 `generate_from_conversations` 报错，校验器现在会提示 |
| 文生视频 → 产物过滤 | 通过 | seedance 异步提交 + 轮询 |

模型选择：网关上 `gpt-image-2` 可用，`gpt-image-2.5` / `qwen-image-3-pro` /
`seedream-v5-pro` 返回 502。网关不提供 embedding 模型，检索链路用本地
`clip-vit-large-patch14` 起一个 jina 协议的 `/v1/embeddings` 服务验证；正式部署需接入
真正的多模态 embedding 服务（jina / dashscope / vllm 协议均已支持）。

## 接入时做的工程改动（摘要）

- serving：按参数名（`*_serving` / `*_servings`）或类型注解识别；构造任意已注册的
  serving 类（VLM / ASR / TTS / 对齐 / 分离 / SED / embedding / rerank / 检索）；
  按算子推断默认 serving 类型。
- 路径：相对输出目录统一落到节点缓存目录下，相对输入根目录按数据集目录解析。
- 存储：节点读取 JSONL 时保留 JSON 类型（字符串 id、嵌套语音记录）。
- 异步：支持 `async def run` 的算子。
- 算子仓：单个算子导入失败不再导致整个注册表无法枚举（distflow）。
- 算子命名：合并前有 10 个语音 / 视觉生成算子的 run() 参数不符合 `input_` / `output_` 规范。
  已在算子仓 PR #7 统一改名：`*_output_key` → `output_*_key`、`progress_dir` → `output_progress_dir`，
  `resume` / `policy` / `short_audio_transport` 移到 `__init__`。`test_register` 现为 0 违规。
  这是不兼容改名，外部调用方需同步参数名。
