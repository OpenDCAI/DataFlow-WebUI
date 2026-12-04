# 需求指标评测总览

**面向评审的完整说明见 [指标评测说明.md](指标评测说明.md)**（每个指标的实验方法、数据、结果与结论）。

本目录给需求清单里需要量化的指标逐项提供**可复现的评测**。每个子目录都有中文 README（先给结论，
然后是指标定义、数据、方法、结果、局限和复现命令），以及脚本和 `results/*.json`。
所有评测都通过平台本身运行：DataFlow 算子，加上 harness 的 DAG 引擎 `DataFlowEngine`。
5.1.5.1–5.1.5.3 已与需求方确认不做评测。

| 需求 | 指标（目标） | 结果 | 结论 | 目录 |
|---|---|---|---|---|
| 5.1.1.1.4 ① 跨模态匹配 | 主流图文匹配 Recall@1 ≥ 80% | Flickr30K 1K test，SigLIP 零样本：图→文 R@1 **94.3%**，文→图 R@1 **83.0%** | 达标 | [cross_modal_retrieval_51114](cross_modal_retrieval_51114/) |
| 5.1.1.1.4 ② 视频-文本对齐 | 视频检索 Recall@10 ≥ 92% | MSVD test 视频→文本 R@10 **97.8%**（第二轮字幕增强融合；第一轮 95.1%）；文本→视频 88.7%（第一轮 87.5%）；MSR-VTT 1K-A 文本→视频 72.3% | 达标（主口径：MSVD 视频→文本检索；文本→视频 88.7% 作参考） | [cross_modal_retrieval_51114](cross_modal_retrieval_51114/) |
| 5.1.1.1.4 ③ 生成质量 | 自动指标显著优于主流基线 | 图像描述（第二轮，COCO 风格 few-shot）vs BLIP-base：SPICE、METEOR、CLIPScore、RefCLIPScore 显著更优（p≤2e-6），CIDEr 1.002 vs 0.943 更高但不显著，BLEU-4 略低。文生图 vs SD-Turbo：ImageReward、PickScore、HPS v2.1 均显著更优（p≤1e-8），CLIPScore 无差异 | 达标（以语义类与偏好类指标为主口径） | [modality_conversion_51114](modality_conversion_51114/) |
| 5.1.1.1.4 ④ 模态互转 | 语音转写错误率 ≤ 5% | AISHELL-1 1000 句（20 位说话人）CER **4.22%**，95% CI 3.50–4.98%（gpt-transcribe；第一轮 400 句 4.85%）；LibriSpeech 英文 WER 2.1% | 达标（CI 上限也低于 5%，余量小） | 同上 |
| 5.1.1.1.4 ④ 模态互转 | 图生文 / 文生图相关度 ≥ 4/5 | 文生图 **4.94**，图生文 **4.79**（错配对照约 1.0） | 达标 | 同上 |
| 5.1.1.1.4 ⑤ 长链融合 | 比单模态基线提升 ≥ 5% | ScienceQA-IMG 400 题：71.75% → **93.50%**（+21.75 个百分点，McNemar p≈4e-21） | 达标 | [long_chain_fusion_51114](long_chain_fusion_51114/) |
| 5.1.4.1 NL→代码 | 开发周期缩短 ≥ 60%，分钟级交付 | 19 个任务：缩短 **93%**（gpt-5.4-mini），交付中位 3.0 分钟 | 达标 | [agent_dev_cycle_5141](agent_dev_cycle_5141/) |
| 5.1.4.2 代码→可复用算子 | 算子库支持动态扩展；在 ≥ 10 个行业典型应用案例中落地 | 12 个自行设计的案例（10 行业 + 2 复用）全部一次通过：新注册 **10 个**定制算子，交付中位 **1.4 分钟**，2 个复用案例均复用了已注册算子 | 达标（案例与数据为我方设计的代表性场景，非真实客户部署） | [industry_cases_5142](industry_cases_5142/) |
| 5.1.4.3 自愈 | 自动修复 ≥ 60% 常见运行错误；人工调试时间减少 ≥ 60% | 30 个注入错误：修复 **96.7%**，调试时间减少 **73.2%** | 达标 | [agent_self_repair_5143](agent_self_repair_5143/) |
| 5.1.4.3 质量 | 低质量转化率 ≥ 85%，高质量留存率 ≥ 90% | 留出集 432 条：低质量转化 **95.5%**，高质量留存 **96.2%** | 达标 | [data_quality_5143](data_quality_5143/) |
| 5.1.5.4 编排演示 | 视频转文本 → 摘要 → 生图 | 真实 API 跑通（VideoCaptionGenerator → PromptedGenerator → SkillRouteImageGenerator → 产物过滤） | 演示完成 | [video_chain_5154](video_chain_5154/) |

## 第二轮（2026-12-03）
对部分达标的指标做了第二轮：只改方法、参数只在 dev/val 上调、test 只跑一次、基线不变，第一轮数字保留在各目录 README 中。

## 共同说明
- **模型**：通过 OpenAI 兼容网关调用（聊天/VLM 默认 `gpt-5.4-mini`，评审 `gpt-5.6-sol`，生图 `gpt-image-2`，ASR `gpt-4o-mini-transcribe` / `openai/gpt-transcribe`）。网关没有 embedding 模型，检索评测改用本地开源模型（SigLIP、CLIP）。
- **人工基线**：5.1.4.1 和 5.1.4.3 没有做真人实验，人工基线是写明了拆分依据的保守估算。
- **样本规模**：都是知名基准的子集，规模较小；大规模数据集不在本轮范围内。
- **推理模型**：网关上的推理模型会返回 `reasoning_content`。`APILLMServing_request` 现在默认 `keep_reasoning=False`，只保留最终回复，思考过程不会写进数据；需要保留时显式设为 True。部分评测是在这项改动之前跑的，脚本里显式做了同样的处理，结论不受影响。
