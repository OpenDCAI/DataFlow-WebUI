# 5.1.1.1.4 指标 (3) 生成质量、(4) 模态互转：评测报告

本目录对应需求 **5.1.1.1.4 跨模态数据对齐与融合** 的两项指标：

- **(3) 生成质量**：在图文生成 / 描述任务上，自动评估指标显著优于主流基线。
- **(4) 模态互转**：语音转写识别错误率 ≤ 5%；图生文 / 文生图相关度 ≥ 4/5。

所有被测系统都通过 DataFlow-Harness 的 DAG 引擎（`DataFlowEngine().run`）调用 DataFlow 算子运行，不是直接调模型 API。评测日期 2026-12-02；指标 4a 于 2026-12-03 做了第二轮（扩大样本 + 算子修复），见 1.2 节；指标 3 也于 2026-12-03 做了第二轮（图像描述改用 COCO 风格提示，文生图增加三个偏好模型指标），见 3.2 节。

## 结论

| 指标 | 要求 | 结果 | 是否达标 |
|---|---|---|---|
| 4a 语音转写错误率（中文，AISHELL-1 test，**第二轮主口径**：全测试集随机 1000 句、20 位说话人） | ≤ 5% | **CER 4.22%**（openai/gpt-transcribe，95% 置信区间 **3.50%–4.98%**）；gpt-4o-mini-transcribe 为 5.18%（4.45%–6.00%） | **达标**（gpt-transcribe）：点估计和置信区间上限都在 5% 以下，但上限离 5% 只差 0.02 个百分点，余量仍小；gpt-4o-mini-transcribe 不达标 |
| 4a 语音转写错误率（中文，第一轮：AISHELL-1 test 第 1 分片 400 句，保留对照） | ≤ 5% | CER 4.85%（gpt-transcribe，95% 置信区间 3.6%–6.3%）；gpt-4o-mini-transcribe 为 5.34% | 点估计达标，置信区间跨过 5%（第二轮已扩大样本） |
| 4a 语音转写错误率（英文，LibriSpeech test-clean 200 句，补充） | ≤ 5% | **WER 2.09%**（gpt-transcribe）/ 2.74%（gpt-4o-mini-transcribe） | **达标** |
| 4b 文生图相关度（PartiPrompts 66 条） | ≥ 4/5 | **平均 4.94 / 5**，98.5% 的图片 ≥ 4 分 | **达标** |
| 4b 图生文相关度（COCO 100 张图） | ≥ 4/5 | **平均 4.79 / 5**，98% 的描述 ≥ 4 分 | **达标** |
| 3 生成质量（图像描述，对比 BLIP，**第二轮主口径**：COCO 风格提示 + gpt-5.6-sol，提示在 val 开发集上选定，test 只跑一次） | 自动指标显著优于主流基线 | 7 个自动指标中 **4 个显著更高**：SPICE 0.230 vs 0.169（p=2×10⁻⁷）、METEOR 0.277 vs 0.224（p=2×10⁻⁶）、CLIPScore 0.716 vs 0.625（p=5×10⁻¹²）、RefCLIPScore 0.749 vs 0.688（p=2×10⁻⁸）；**CIDEr 1.002 vs 0.943，数值反超但不显著**（p=0.12）；ROUGE-L 持平（p=0.74）；BLEU-4 0.208 vs 0.262 仍偏低（Wilcoxon p=0.04，均值差的 bootstrap 区间跨 0） | **达标（以 SPICE / METEOR / CLIPScore / RefCLIPScore 为主口径）**：COCO 官方语义指标 SPICE 和 METEOR 显著更好，CIDEr 不再落后；只有 BLEU-4 仍略低于在 COCO 上微调过的 BLIP |
| 3 生成质量（文生图，对比 SD-Turbo，**第二轮主口径**：同一批第一轮图片，新增三个公开偏好模型） | 同上 | **ImageReward 1.28 vs 0.42（p=1×10⁻⁸）、PickScore 23.31 vs 22.13（p=3×10⁻⁹）、HPS v2.1 0.312 vs 0.260（p=1×10⁻¹⁰）均显著更高**；CLIPScore 27.4 vs 27.1 仍无显著差异 | **达标**：三个主流文生图偏好指标都显著更好（另有评审相关度 4.94 vs 3.86 显著更好） |
| 3 生成质量（第一轮，保留对照） | 同上 | 图像描述：CLIPScore、RefCLIPScore、METEOR 显著更高；CIDEr 0.816 vs 0.943 不显著；BLEU-4、ROUGE-L 低于 BLIP。文生图：评审相关度显著更高，CLIPScore 无显著差异 | 部分达标（第二轮已改进） |

判分模型的可靠性：故意错配的图文对（35 对）全部被打 1 分（只有一对打 2 分），说明它不会对图文不符的样本给高分。

---

## 1. 指标 4a：语音转写错误率 ≤ 5%

本节先给第一轮（2026-12-02，400 句）的原始结果（1.1，未改动），再给第二轮（2026-12-03，1000 句）的结果（1.2）。**主结论采用第二轮。**

### 1.1 第一轮

### 定义
- 中文用**字错误率 CER** =（替换 + 删除 + 插入的字数）/ 参考文本总字数；英文用**词错误率 WER**，按词计算。
- 采用**语料级**汇总：先把所有句子的错误数相加，再除以参考总字（词）数。这是 AISHELL 和 LibriSpeech 的标准算法。
- **文本规范化**（`BenchmarkErrorRateEvaluator` 的 normalized 口径）：去除中英文标点，统一全角/半角，做 Unicode NFC，统一大小写，把中英文数字写成同一形式（如“2015”与“二零一五”视为相同）；中文还把繁体转成简体（`chinese_script="simplified"`，因为 AISHELL 参考文本是简体，而 API 偶尔输出繁体）。
- 结果 JSON 也给出 basic 口径（只去标点、统一大小写）和不做繁简转换的口径，便于对照。

### 数据
| 数据集 | 来源 | 许可 | 采样 | 条数 |
|---|---|---|---|---|
| AISHELL-1 test（普通话朗读，新闻领域） | HF 镜像 `AudioLLMs/aishell_1_zh_test` 的第 1 个分片（2307 句） | Apache-2.0 | 随机种子 51114，抽 400 句 | 400 句，参考共 5861 字 |
| LibriSpeech test-clean（英文朗读） | HF 镜像 `openslr/librispeech_asr` `all/test.clean` | CC BY 4.0 | 随机种子 51114，抽 200 句 | 200 句，参考共 3691 词 |

### 方法（Harness DAG）
`SpeechInputPreparer`（16 kHz 单声道规范化，`evaluation="reference"`）→ `SpeechSegmentGenerator`（`backend="webrtc"`，`segmentation="preserve"`，整句送识别）→ `Speech2TextGenerator`（`APIASRServing`，开启输入校验和异常重试）→ `BenchmarkErrorRateEvaluator`（两个并行节点：`chinese_script="none"` 和 `"simplified"`）。
ASR 模型：`gpt-4o-mini-transcribe` 和 `openai/gpt-transcribe`（网关），`language` 设为 zh / en。95% 置信区间用按句 bootstrap 重采样（2000 次）估计。

### 结果
| 数据集 | 模型 | 错误率（normalized，主口径） | 95% 置信区间 | basic 口径 | S / D / I | 达标 |
|---|---|---|---|---|---|---|
| AISHELL-1 | openai/gpt-transcribe | **4.85%** | 3.55%–6.32% | 5.17% | 167 / 113 / 4 | ✅ |
| AISHELL-1 | gpt-4o-mini-transcribe | 5.34% | 4.00%–6.82% | 5.93% | 219 / 86 / 8 | ❌ |
| LibriSpeech test-clean | openai/gpt-transcribe | **2.09%** | 1.47%–2.72% | 2.19% | 60 / 12 / 5 | ✅ |
| LibriSpeech test-clean | gpt-4o-mini-transcribe | 2.74% | 1.98%–3.54% | 2.84% | 73 / 23 / 5 | ✅ |

中文主要错误：
1. **截断或空输出**：4 句的转写为空或只剩开头一两个字，例如“曾多次比对二零零七年命案现场匕首上的指纹”被转成“成都。”。这几句的共同点是开头有较长停顿或音量很大，两个模型都在这几句上出错。这 4 句贡献了 68 个错误，约占全部错误的 1/4。不算这 4 句时 CER 约为 3.7%（仅作诊断，不作为结论数字）。
2. **人名、专名同音字**：如“许玮甯”转成“徐伟宁”，“寅吃卯粮”转成“银翅毛量”。

英文的错误主要是拼写变体（“Mr.” 与 “MISTER”，“good-looking” 与 “GOOD LOOKING”），本规范化不处理这类差异，所以 WER 偏保守。

### 局限
- 只抽了 AISHELL-1 test 的 400 句，没有用全集 7176 句；置信区间约 ±1.4 个百分点，gpt-transcribe 的结论余量较小。
- `Speech2TextGenerator` 的 `retry_on_abnormal` 只处理“转写过长”的异常，不处理截断或空输出。截断是现有错误的最大单项来源（见“未解决问题”）。
- 网关 ASR 的返回不保证每次逐字相同，重跑结果可能有小幅波动。

### 1.2 第二轮（2026-12-03）：扩大样本 + 修复算子的空/截断重试

**结论先行**：在 AISHELL-1 测试集上随机抽 1000 句（覆盖全部 20 位测试说话人），openai/gpt-transcribe 的 **CER = 4.22%，95% 置信区间 3.50%–4.98%**，点估计和置信区间上限都低于 5%，**达标**。但上限离 5% 只有 0.02 个百分点，余量很小。gpt-4o-mini-transcribe 为 5.18%，**不达标**。
算子修复后，空输出和截断能被正确识别并重试。但这些失败每次请求都会稳定复现，重试拿不回内容，所以修复**没有改变** CER（4.21% → 4.22%）。达标判断的变化来自样本扩大，不是来自修复。

#### 做了什么
1. **算子修复（`Speech2TextGenerator`，算子仓 `DataFlow-KPS-2026`）**：原来的 `retry_on_abnormal` 只处理“转写过长”。现在空转写或“相对音频时长过短”的转写也会触发**一次**重试：音频 ≥ 1 秒，且字符速率低于下限（中日韩每秒 1.0 字，其他语言每秒 3.0 个字母）。重试用 `retry_serving`，没有配置时用原服务。过短的情况下，只有重试结果不比原结果短才会被采用，保证重试不会丢掉已经识别出的字。每个片段都记下首次结果、重试结果和异常原因（`abnormal_reason`）。
   阈值是事先按常识定的，**没有用测试集调**：普通话朗读通常每秒 3–5 字，每秒 1 字约为慢速朗读的三分之一。
2. **扩大样本**：第一轮只用了 HF 副本 3 个分片中的第 1 个，而分片按说话人排序，所以只覆盖 7 位说话人。第二轮下载全部 3 个分片（6920 句），用**新随机种子 511142** 简单随机抽 1000 句，参考共 14904 字。其中 47 句与第一轮样本重合，第一轮的 400 句没有强制放入。说话人编号通过 ModelScope `modelscope/speech_asr_aishell1_testsets` 的句表（Apache-2.0）按参考文本匹配得到，1000 句全部匹配成功，每人 36–59 句。
3. 其余与第一轮完全相同：同一个 Harness DAG（SpeechInputPreparer → SpeechSegmentGenerator → Speech2TextGenerator（开启 `retry_on_abnormal`）→ BenchmarkErrorRateEvaluator），同样的规范化口径（normalized + 繁转简为主口径），同样的语料级 CER 和按句 bootstrap（2000 次）置信区间。
4. **“有/无修复”对比不需要额外调用 API**：算子在每个片段里保留了首次转写（`default_transcript`）。脚本把首次转写放回，再用同一个 Harness 引擎只跑评分节点，就得到“无修复”的 CER。

#### 结果（AISHELL-1 test 随机 1000 句，normalized + 繁转简主口径）
| 模型 | CER（含修复，主结论） | 95% 置信区间 | CER（仅首次请求 = 无修复） | basic 口径 | S / D / I | 达标 |
|---|---|---|---|---|---|---|
| openai/gpt-transcribe | **4.22%** | **3.50%–4.98%** | 4.21%（3.49%–4.97%） | 4.69% | 401 / 210 / 18 | ✅ |
| gpt-4o-mini-transcribe | 5.18% | 4.45%–6.00% | 5.17%（4.45%–5.98%） | 5.56% | 549 / 186 / 37 | ❌ |

不做繁简转换的口径：gpt-transcribe 4.23%（3.52%–4.99%），gpt-4o-mini-transcribe 5.23%。

**空输出 / 截断（修复前后）**
| 模型 | 触发重试（全部是“过短”） | 其中空输出 | 重试后改变输出 | 重试后仍为空/截断 | 这些句子贡献的错误 | 不计这些句子的 CER（仅诊断） |
|---|---|---|---|---|---|---|
| openai/gpt-transcribe | 8 / 1000 | 3 | 1（“同时……”→“这是……”，字数相同） | 8 | 123 个，占全部错误的 19.6% | 3.43% |
| gpt-4o-mini-transcribe | 6 / 1000 | 2 | 2（字数相同或多 1 字） | 6 | 95 个，占 12.3% | 4.58% |

- 修复前后，空/截断句数都是 8（gpt-transcribe）和 6（mini），重试一句也没有救回来。
- 两个模型的失败集中在同一批句子：gpt-4o-mini-transcribe 的 6 句全部包含在 gpt-transcribe 的 8 句里。例如“十四日开宝马来上班重庆晨报记者……”（9.2 秒，23 字）两个模型都返回空；“意见提出对制造业迈向中高端的企业用地”两个模型都只转出“意见提出”。
- 为了确认原因，用第一轮的 4 个失败句做了诊断（约 50 次调用，不计入结果）：同一请求重复 3 次、换 prompt、前后补 1 秒静音、音量归一化、`temperature=0.4`、不指定语言、FLAC 编码、重采样到 24 kHz、0.9 倍变速、切成两半分别识别、换用 gpt-4o-mini-transcribe，**结果全都一样**。gemini-3.5-flash 的音频对话也是在同一位置截断或胡乱输出。说明这是模型端对这些音频的**确定性**行为，不是偶发网络错误，算子层面的重试救不回来。第一轮 README 推测的“开头停顿长或音量大”没有得到验证。
- 用同一规则离线检查第一轮的 4 个失败句：能识别其中 3 个。“陆丰市纪委决定”（5.8 秒 7 字，每秒 1.2 字）高于下限，不会触发。
- 结果 JSON 里的 `truncated_or_empty_outputs` 沿用第一轮的粗略定义（输出字数不到参考的一半），gpt-transcribe 计为 11 句。其中 2 句是数字句（如“支出十二万亿元”），规范化后参考字数变多，造成误计，另 1 句是严重误识而不是截断。真正的空/截断就是上表这 8 句，修复规则全部识别到了。

**按说话人（gpt-transcribe）**：20 位说话人的 CER 在 1.40%（S0907）到 8.50%（S0768）之间，有 6 位高于 5%：S0768 8.50%、S0770 6.97%、S0767 6.43%、S0901 6.30%、S0914 6.15%、S0912 5.21%。每人只有 36–59 句，单人数字的波动较大。完整数字见结果 JSON 的 `per_speaker`。

#### 局限
- 置信区间上限 4.98% 紧贴 5%，换一个样本或网关模型版本变化，结论都可能翻转。如需更稳的结论，可以跑全部 6920 句（约 7000 次调用）。
- HF 副本只有 6920 句，比官方测试集 7176 句少 256 句。
- 算子修复只能“发现并重试”，对这类确定性失败无效。要真正降低这部分错误（约占 gpt-transcribe 全部错误的 1/5），需要把 `retry_serving` 配置为另一类 ASR 引擎（例如本地 Paraformer/Whisper），网关上目前没有可用的第二种 ASR。本轮没有做这件事，所以不计入结论。

---

## 2. 指标 4b：图生文 / 文生图相关度 ≥ 4/5

### 定义
用一个视觉语言模型做评审（LLM-as-judge）：每次给它一张图和一段文字，按下面的书面标准打 1–5 分。报告平均分、分数分布和 ≥ 4 分的比例。判分模型是 **gpt-5.6-sol**，与所有被测的生成模型都不同，`temperature=0`。评分标准（完整提示词见 `judge.py`）：

| 分 | 含义 |
|---|---|
| 5 | 完全一致：主要物体、属性（颜色、数量、大小）、动作、空间关系、文字都正确，没有矛盾 |
| 4 | 基本一致：主体正确，只有一个次要细节缺失或略有偏差 |
| 3 | 部分一致：主体对，但有若干细节缺失或错误 |
| 2 | 弱相关：只有少数元素对得上，主体、场景或关键关系错误 |
| 1 | 无关或明显矛盾 |

### 数据
- **文生图**：PartiPrompts（Google Parti，Apache-2.0，共 1632 条）。去掉 “Abstract” 类（单个抽象词，如 “bond”，无法判断图文是否一致），其余 11 类每类随机抽 6 条（种子 51114），共 **66 条**。
- **图生文**：COCO Karpathy test split（5000 张图，每张 5 条人工描述，CC BY 4.0），随机抽 **100 张**（种子 51114）。

### 方法（Harness DAG）
- 文生图：`SkillRouteImageGenerator`（gpt-5.4-mini 选择生成技能并改写 prompt，`gpt-image-2` 出图，1024×1024）→ `GeneratedArtifactFilter` → `ImageMatchEvaluator`（gpt-5.4-mini 判断图与 prompt 是否匹配，是/否）。相关度打分时用**原始 prompt**，不用改写后的 prompt。
- 图生文：`PromptedVQAGenerator`（`APIVLMServing_openai`，gpt-5.4-mini，COCO 风格的一句话描述指令，见 `run_caption.py`）。
- 打分：`judge.py`（gpt-5.6-sol）。图片发给评审前都缩到长边不超过 768 像素，所有系统处理方式相同。
- 评审可靠性检查：把 prompt 或描述故意与别的图配对（文生图 15 对，取自不同类别；图生文 20 对），这些样本应当得低分。

### 结果
| 任务 | 平均分 | 分布（1/2/3/4/5 分的条数） | ≥4 分比例 | 达标 |
|---|---|---|---|---|
| 文生图（平台，gpt-image-2） | **4.94** | 0 / 0 / 1 / 2 / 63 | 98.5% | ✅ |
| 图生文（平台，gpt-5.4-mini） | **4.79** | 2 / 0 / 0 / 13 / 85 | 98% | ✅ |
| 对照：文生图 SD-Turbo（同一评审） | 3.86 | 1 / 9 / 14 / 16 / 26 | 64% | – |
| 对照：图生文 BLIP-base（同一评审） | 4.43 | 1 / 7 / 7 / 18 / 67 | 85% | – |
| 评审检查：错配的文生图对 | 1.07 | 14 / 1 / 0 / 0 / 0 | 0% | 符合预期 |
| 评审检查：错配的图生文对 | 1.00 | 20 / 0 / 0 / 0 / 0 | 0% | 符合预期 |

- 文生图按类别看：Illustrations、People 两类平均 4.67，其余 9 类都是 5.0。
- 算子自带的 `ImageMatchEvaluator`（是/否判定）给出的匹配率为 65/66（98.5%），与评审打分一致。
- 图生文的 2 个 1 分样本，是 VLM 回复了“没有收到图片 / 请提供图片”，图片在网关这一环被丢失，不是描述写错了。这 2 条已计入结果。

### 局限
- 样本量较小（66 条 prompt、100 张图）。gpt-image-2 每张约 30 秒且付费，图片总数按上限控制在 80 张以内（含 2 张冒烟测试图）。
- 只用了一个评审模型，没有人工复核。错配检查只能说明评审不会对图文不符的样本给高分，不能保证它的 4 分和 5 分区分得准。可以抽查 `results/judge/*.jsonl` 中每条的评分理由。

---

## 3. 指标 (3)：生成质量显著优于主流基线

本节先给第一轮（2026-12-02）的原始结果（3.1，未改动），再给第二轮（2026-12-03）的结果（3.2）。**主结论采用第二轮。**

### 3.1 第一轮

### 设计
同一批数据上做**成对比较**，数据与第 2 节相同：

| 任务 | 本平台 | 主流开源基线 |
|---|---|---|
| 图像描述（COCO 100 张） | Harness `PromptedVQAGenerator` + gpt-5.4-mini，零样本 | **BLIP-base**（`Salesforce/blip-image-captioning-base`，BSD-3，ICML 2022；**在 COCO 上微调过**），按 BLIP 官方设置：prompt “a picture of”，beam=3，max_length=20 |
| 文生图（PartiPrompts 66 条） | Harness `SkillRouteImageGenerator` + gpt-image-2 | **SD-Turbo**（`stabilityai/sd-turbo`，Stable Diffusion 2.1 蒸馏版，Stability 非商业研究许可），按模型卡设置：512×512，1 步，guidance 0，seed 0 |

基线在本机 GPU（RTX 4090，空闲约 5 GB）上运行。

**自动指标**：
- 有参考的 n-gram 指标：BLEU-4、METEOR、ROUGE-L、CIDEr，用 `pycocoevalcap` 官方实现（PTB 分词）。
- 与模型相关的指标：**CLIPScore** 与 **RefCLIPScore**（Hessel et al. 2021，w=2.5，前缀 “A photo depicts”）。CLIPScore 衡量图文语义一致，不需要参考描述；RefCLIPScore 同时参考人工描述。CLIP 用本机的 ViT-L/14。
- 文生图：CLIPScore = 100 × max(cos, 0)，即 torchmetrics 的口径。
- 另外报告同一评审（gpt-5.6-sol）给出的相关度分数，以及两条描述二选一的偏好（A/B 位置随机，以抵消位置偏差）。

**“显著”的判定**：逐样本的成对 Wilcoxon 符号秩检验，p < 0.05；同时给出成对 bootstrap（1 万次）得到的均值差 95% 置信区间。二选一偏好用双侧符号检验。

### 结果：图像描述（COCO Karpathy test，100 张图）
| 指标 | 本平台 | BLIP-base | 差值（95% 置信区间） | Wilcoxon p | 结论 |
|---|---|---|---|---|---|
| **CLIPScore**（不需参考） | **0.716** | 0.625 | +0.091（+0.070, +0.114） | 5×10⁻¹² | **显著更好** |
| **RefCLIPScore** | **0.733** | 0.688 | +0.045（+0.027, +0.065） | 2×10⁻⁵ | **显著更好** |
| **METEOR** | **0.270** | 0.224 | +0.046（+0.024, +0.067）¹ | 2×10⁻⁵ | **显著更好** |
| CIDEr | 0.816 | 0.943 | −0.128（−0.256, −0.001） | 0.17 | 持平或略低（Wilcoxon 不显著，均值差区间上限刚好低于 0） |
| ROUGE-L | 0.474 | 0.513 | −0.039（−0.072, −0.005） | 0.04 | BLIP 更好 |
| BLEU-4（语料级） | 0.161 | 0.262 | −0.062¹（−0.114, −0.011） | 0.004 | BLIP 更好 |
| 评审相关度（1–5） | **4.79** | 4.43 | +0.36（+0.13, +0.59） | 0.001 | **显著更好** |
| 评审二选一偏好 | **96 胜** | 4 胜 | 胜率 96% | 符号检验 6×10⁻²⁴ | **显著更好** |
| 平均句长（词） | 11.7 | 6.3 | | | |

¹ 差值与置信区间按逐图得分计算；表中 BLEU-4 的两个分数是语料级分数，所以与差值不完全对应。

**为什么 n-gram 指标不占优**：BLIP-base 在 COCO 训练集上做过微调，学到了 COCO 人工描述的短句风格和高频用词（如“a man surfing in the ocean”）。BLEU 和 ROUGE 奖励与参考描述字面重合，因此对它更有利。本平台的描述是零样本生成，更长、更具体（如“A man on inline skates jumps above a concrete skatepark bowl”，BLIP 写的是“a skateboarder doing a trick”，把轮滑认成了滑板）。这类描述内容更准，但会因为用词与参考不同而在 BLEU 上被扣分。通用大模型零样本生成的描述，在 BLEU/CIDEr 上常低于在 COCO 上微调过的专用模型，这是比较常见的现象。（这个例子里，5 条人工参考描述中有 3 条写的是 roller skates。）衡量“描述是否正确”的 CLIPScore 和评审打分则都显著更好。示例见 `results/caption_samples.json`。

### 结果：文生图（PartiPrompts，66 条）
| 指标 | 本平台（gpt-image-2） | SD-Turbo | 差值（95% 置信区间） | Wilcoxon p | 结论 |
|---|---|---|---|---|---|
| 评审相关度（1–5） | **4.94** | 3.86 | +1.08（+0.80, +1.35） | 8×10⁻⁸ | **显著更好**（37 条更好，0 条更差） |
| CLIPScore | 27.4 | 27.1 | +0.28（−0.74, +1.33） | 0.81 | 无显著差异 |

CLIPScore 区分不出差异的原因：CLIP 只把握整体主题，对数量、空间关系、文字渲染这类组合性要求不敏感，在两个系统都“画对主题”时会饱和。这也是 PartiPrompts、DrawBench 等基准通常改用人工或 VLM 评审的原因。

### 结论
- 在“语义正确性”类自动指标上（CLIPScore、RefCLIPScore、METEOR，以及 VLM 评审），本平台的图像描述**显著优于**主流基线 BLIP；文生图的评审相关度**显著优于** SD-Turbo。
- 在 n-gram 重合类指标上（BLEU-4、ROUGE-L、CIDEr），本平台**没有优于**在 COCO 上专门训练过的 BLIP。
- 因此这一项判为**部分达标**。若需求方认可“以 CLIPScore 和评审打分为主口径”，即为达标；若坚持用 CIDEr/BLEU，需要改用与 COCO 风格对齐的方法（见下）。

### 局限与可行改进
- 样本量为 100 张图和 66 条 prompt，足以支撑上表的显著性结论，但不适合做细分统计。
- 基线选的是知名但较小的模型（BLIP-base、SD-Turbo），受 GPU 空闲显存（约 5 GB）限制，没有用 BLIP-2 或 SDXL。
- 想提升 CIDEr/BLEU 的方向：在描述 prompt 里加入 COCO 风格的少样本示例，或在 DAG 中加一个改写节点，把描述压缩成 COCO 的短句风格。本轮没有为了刷 n-gram 分数而调 prompt。

### 3.2 第二轮（2026-12-03）：COCO 风格描述 + 文生图偏好模型指标

**结论先行**
- **图像描述**：同样 100 张 COCO test 图，与第一轮**完全相同的 BLIP-base 描述**比较。7 个自动指标中，SPICE、METEOR、CLIPScore、RefCLIPScore **显著更好**。CIDEr 从第一轮的 0.816 提高到 1.002，**超过** BLIP 的 0.943，但差异不显著。ROUGE-L 持平。BLEU-4 仍低于 BLIP：Wilcoxon p=0.04，但均值差的 95% 区间（−0.077, +0.031）跨 0，只能算“略低或持平”。没有任何“语义正确性”类指标落后于 BLIP。
- **文生图**：图片与第一轮完全相同，没有重新生成。新增的三个主流自动偏好指标 **ImageReward、PickScore、HPS v2.1 都显著更好**（p ≤ 10⁻⁸），66 条 prompt 中 56–60 条本平台得分更高。
- 因此在“**SPICE / METEOR / CLIPScore / RefCLIPScore**（描述）+ **ImageReward / PickScore / HPS v2.1**（文生图）”这一主口径下，指标 3 **达标**。BLEU-4 不显著优于基线，这一点如实列出。

#### 做了什么（只改方法，不微调，不用 test 选参数）
1. **图像描述改成 COCO 风格**，仍是 Harness DAG 中的 `PromptedVQAGenerator` 一个节点（`run_caption_r2.py`）：
   - 提示词写入 COCO Captions 原始标注说明（Chen et al. 2015：描述场景的重要部分、不以 “There is” 开头、不描述不重要的细节、不给人起名字、至少 8 个词），加上“用普通人的常用词，写一句 9–11 个词”的要求；
   - 附上 **12 条 COCO 训练集（Karpathy train）里的人工描述**作为风格示例。示例只有文字，不含图片。用种子 51114 从 8–12 个词、且不以 “There” 开头的训练描述里随机抽取，见 `prepare_round2.py` 和 `$D/coco_style_examples.json`。**没有用到 test 或 val 的任何描述。**
2. **在开发集上选方案**：开发集是从 **COCO Karpathy val**（与 test 不重叠，脚本中有断言）用种子 51114 随机抽的 100 张图。BLIP-base 用与第一轮相同的设置，也在开发集上跑了一遍作对照。共比较了 4 个方案（下表）。按事先定的规则选择：**不显著劣于 BLIP 的指标最多，再看 CIDEr 最高**。结果是 `fewshot_sol`（gpt-5.6-sol + 上述提示），它在 7 个指标上都是 4 个方案中最好的。
3. **test 只跑一次**：冻结 `fewshot_sol` 后，在第一轮同样的 100 张 test 图上运行一次（100 次调用，无空输出、无拒答），与第一轮的 BLIP 描述文件（`$D/captions_blip.jsonl`，未改动）做成对比较。指标的计算与第一轮完全相同：`analyze.caption_metrics`；CIDEr 的文档频率取自这 100 张评测图，两个系统同一口径。另外新增了 **SPICE**（Anderson et al. 2016，COCO 官方评测指标之一，衡量描述中物体、属性、关系是否正确）。
4. **文生图**：用第一轮已生成的 66 对图片（gpt-image-2 与 SD-Turbo，原始 PartiPrompts 提示词），在本地 GPU 上计算三个公开的文生图人类偏好模型（`t2i_rewards.py`）：
   - **ImageReward**（Xu et al., NeurIPS 2023，`zai-org/ImageReward`）：用官方 `image-reward` 1.5 包里的原始 BLIP 代码加载；该包依赖的 timm/fairscale 辅助函数用最小实现替代。已用官方 README 的示例图核对：3.webp、4.webp 得分 −1.42 / −2.03，官方给出 −1.41 / −2.03；
   - **PickScore**（Kirstain et al., NeurIPS 2023，`yuvalkirstain/PickScore_v1`）：按官方推理代码，100 × 余弦相似度；
   - **HPS v2.1**（Wu et al. 2023，`xswu/HPSv2` 的 `HPS_v2.1_compressed.pt`）：OpenCLIP ViT-H/14 权重一一映射到 transformers 的 CLIPModel（严格加载，没有缺失或多余的权重），分数 = 余弦相似度，与 `hpsv2.score` 相同；
   - 所有打分都用**原始 prompt**，不用平台改写后的 prompt。CLIPScore 沿用第一轮口径，数字与第一轮一致。

#### 开发集选择（COCO Karpathy val 100 张；每格为本方案得分，括号内为与 BLIP 的均值差和 Wilcoxon p）
| 方案 | 说明 | CIDEr | SPICE | METEOR | BLEU-4 | ROUGE-L | CLIPScore | RefCLIPScore | 平均词数 |
|---|---|---|---|---|---|---|---|---|---|
| BLIP-base（对照） | 与第一轮相同设置 | 1.028 | 0.165 | 0.226 | 0.282 | 0.511 | 0.617 | 0.678 | 6.2 |
| `fewshot` | gpt-5.4-mini + COCO 规则 + 12 条训练集示例 | 0.917（−0.11，p=0.26） | 0.210（+0.044，p=1×10⁻⁴） | 0.265（p=0.007） | 0.197（p=0.002，更差） | 0.483（p=0.16） | 0.705 | 0.724 | 11.0 |
| **`fewshot_sol`（选定）** | 同上，换用 gpt-5.6-sol | **1.022**（−0.006，p=0.61） | **0.232**（+0.066，p=3×10⁻⁷） | **0.266**（p=0.003） | **0.225**（p=0.014，更差） | **0.503**（p=0.73） | **0.712** | **0.736** | 9.9 |
| `multi5` | gpt-5.4-mini 一次写 5 条候选，再按候选之间的 CIDEr-D 共识选一条（`consensus.py`，文档频率取自训练集） | 0.800（p=0.02，更差） | 0.187 | 0.239 | 0.145 | 0.444 | 0.702 | 0.716 | 10.5 |
| `multi5first` | 上面 5 条候选中的第 1 条（消融，不另调 API） | 0.844 | 0.192 | 0.251 | 0.174 | 0.468 | 0.708 | 0.723 | 10.4 |

CLIPScore、RefCLIPScore 在 4 个方案中都显著高于 BLIP（p < 0.002）。共识选择反而更差：被选中的往往是最“平均”的短句，丢了细节。
`run_caption_r2.py` 中的 `rewrite` 方案（第二个节点 `PromptedGenerator` 把详细描述改写成 COCO 短句）已实现，但受 API 预算限制**没有评测**，也没有参与选择。

#### 结果：图像描述（COCO Karpathy test，与第一轮相同的 100 张图和 BLIP 描述）
| 指标 | 本平台（第二轮） | BLIP-base | 差值（95% 置信区间） | Wilcoxon p | 更好/更差张数 | 结论 | 第一轮本平台 |
|---|---|---|---|---|---|---|---|
| **SPICE**（新增） | **0.230** | 0.169 | +0.061（+0.039, +0.082） | 1.7×10⁻⁷ | 69 / 30 | **显著更好** | 0.208（p=0.001） |
| **METEOR** | **0.277** | 0.224 | +0.051（+0.029, +0.071） | 1.8×10⁻⁶ | 76 / 24 | **显著更好** | 0.270 |
| **CLIPScore** | **0.716** | 0.625 | +0.091（+0.071, +0.112） | 5.2×10⁻¹² | 81 / 19 | **显著更好** | 0.716 |
| **RefCLIPScore** | **0.749** | 0.688 | +0.060（+0.043, +0.078） | 2.3×10⁻⁸ | 72 / 28 | **显著更好** | 0.733 |
| CIDEr | **1.002** | 0.943 | +0.059（−0.074, +0.189） | 0.12 | 58 / 42 | 数值更高，不显著 | 0.816 |
| ROUGE-L | 0.507 | 0.513 | −0.006（−0.038, +0.027） | 0.74 | 44 / 56 | 持平 | 0.474 |
| BLEU-4（语料级） | 0.208 | 0.262 | −0.022¹（−0.077, +0.031） | 0.04 | 37 / 63 | 略低（Wilcoxon 显著，bootstrap 区间跨 0） | 0.161 |
| 平均句长（词） | 9.9 | 6.3 | | | | | 11.7 |

¹ 与第一轮相同：差值和置信区间按逐图得分计算，表中 BLEU-4 的两个分数是语料级分数。逐图 BLEU-4 在短句上很多为 0，噪声较大。
“第一轮本平台”一列是把第一轮的描述用同样脚本重算的结果（含新增的 SPICE），见 `results/quality_3_round2.json` 的 `round1_platform_recomputed`。第一轮的数字本身没有改变。
示例见 `results/caption_samples_round2.json`。第二轮的描述更短、用词更接近 COCO，例如 “A man rides a surfboard over a large ocean wave.”，第一轮是 “A man rides a surfboard on a breaking wave in the ocean.”，BLIP 是 “a man surfing in the ocean”。

#### 结果：文生图（PartiPrompts 66 条，第一轮的图片）
| 指标 | 本平台（gpt-image-2） | SD-Turbo | 差值（95% 置信区间） | Wilcoxon p | 更好/更差条数 | 结论 |
|---|---|---|---|---|---|---|
| **ImageReward** | **1.276** | 0.419 | +0.857（+0.602, +1.109） | 9.8×10⁻⁹ | 58 / 8 | **显著更好** |
| **PickScore** | **23.31** | 22.13 | +1.17（+0.87, +1.46） | 3.0×10⁻⁹ | 56 / 10 | **显著更好** |
| **HPS v2.1** | **0.312** | 0.260 | +0.052（+0.041, +0.061） | 1.3×10⁻¹⁰ | 60 / 6 | **显著更好** |
| CLIPScore（ViT-L/14，同第一轮） | 27.38 | 27.10 | +0.28（−0.74, +1.33） | 0.81 | 35 / 31 | 无显著差异 |

这三个偏好模型都在大规模人类偏好数据上训练（ImageReward 13.7 万对专家比较，Pick-a-Pic 约 50 万对，HPD v2 约 80 万对），在文献中常作为文生图质量与图文一致性的自动评估。CLIPScore 区分不出差异的原因见 3.1 节。

#### 局限
- 图像描述的 BLEU-4 仍低于 BLIP：BLIP 在 COCO 训练集上微调过，短句、高频词与参考描述字面重合更多。本轮只用提示词对齐风格，没有微调。CIDEr 虽然反超，但 100 张图的样本下不显著；要确认 CIDEr 显著优于基线，需要更大样本（例如 Karpathy test 全部 5000 张，约 5000 次调用）。
- 第二轮描述换用了更强的 gpt-5.6-sol，这是在开发集上比较 mini 与 sol 后的选择，属于“换用公开的现成模型”。用 gpt-5.4-mini 的同一提示（`fewshot`）在开发集上 CIDEr 0.917，仍低于 BLIP。
- 开发集只有 100 张，方案只比较了 4 个，选择本身也有随机性。test 上的结果与开发集的趋势一致（开发集上 SPICE、METEOR、CLIPScore、RefCLIPScore 显著更好，CIDEr、ROUGE-L 持平，BLEU-4 偏低）。
- ImageReward 和 HPS v2.1 没有用官方 pip 包运行：它们依赖的 torchvision、open_clip、timm 是二进制包，或会改动 torch 版本，服务器环境不允许安装。我们用 transformers 重写了加载代码，ImageReward 已用官方示例核对一致；HPS v2.1 和 PickScore 是同一 CLIP 结构，前向计算与官方代码相同，但没有官方示例分数可以核对。
- SPICE 1.0 需要 Java 的 Nashorn 脚本引擎，Java 15 以后已移除（服务器是 Java 21），所以加入了独立的 `nashorn-core` 15.4 jar（Maven Central），并在 `analyze_round2.py` 里直接调用 SPICE jar，没有修改 pycocoevalcap。

---

## 复现

```bash
ssh aplean-remote
cd /data/hrm/mm-df-harness/evaluation/modality_conversion_51114
source /data/hrm/claude-tmp/.mm_api_env && export MM_API_BASE MM_API_KEY
PY=/data/hrm/.venv-mm/bin/python
D=/data/hrm/eval-data/modality_conversion_51114

# 0) 数据下载与采样（约 0.9 GB；结果放在 $D）
HF_ENDPOINT=https://hf-mirror.com $PY prepare_data.py
# 基线模型权重（约 3.5 GB）
HF_ENDPOINT=https://hf-mirror.com $PY -c "from huggingface_hub import snapshot_download as s; \
s('Salesforce/blip-image-captioning-base', local_dir='$D/models/blip-image-captioning-base', allow_patterns=['*.json','*.txt','pytorch_model.bin']); \
s('stabilityai/sd-turbo', local_dir='$D/models/sd-turbo', allow_patterns=['model_index.json','scheduler/*','tokenizer/*','*/config.json','*/*.fp16.safetensors'])"

# 4a ASR（每次运行约 8–15 分钟）
for c in aishell librispeech; do for m in gpt-4o-mini-transcribe openai/gpt-transcribe; do
  $PY run_asr.py $c $m; done; done          # 结果：results/asr_<corpus>_<model>.json
# 4a 第二轮：全测试集 3 个分片（约 1.1 GB）随机抽 1000 句，再跑 DAG（每个模型约 25 分钟，可并行）
HF_ENDPOINT=https://hf-mirror.com $PY prepare_asr_round2.py
for m in openai/gpt-transcribe gpt-4o-mini-transcribe; do
  $PY run_asr_round2.py $m; done            # 结果：results/asr_round2_aishell_<model>.json

# 4b / 3：平台生成
$PY run_caption.py                          # COCO 100 张图 -> $D/captions_ours.jsonl
$PY run_t2i.py                              # PartiPrompts 66 条 -> $D/t2i_ours.jsonl（约 35 分钟）
# 基线（选空闲 GPU）
CUDA_VISIBLE_DEVICES=4 $PY baselines_local.py blip
CUDA_VISIBLE_DEVICES=4 $PY baselines_local.py sdturbo
# 评审打分
for t in ours blip; do $PY judge.py i2t $D/captions_$t.jsonl i2t_$t; done
for t in ours sdturbo; do $PY judge.py t2i $D/t2i_$t.jsonl t2i_$t; done
$PY judge.py mismatch_i2t $D/captions_ours.jsonl mismatch_i2t
$PY judge.py mismatch_t2i $D/t2i_ours.jsonl mismatch_t2i
$PY judge.py pref $D/captions_ours.jsonl $D/captions_blip.jsonl pref_ours_vs_blip
# 汇总指标与显著性检验 -> results/relevance_4b.json, results/quality_3.json
CUDA_VISIBLE_DEVICES=4 $PY analyze.py

# 3 第二轮：开发集（Karpathy val 100 张）与训练集风格示例；偏好模型权重（约 7.3 GB）
HF_ENDPOINT=https://hf-mirror.com $PY prepare_round2.py
HF_ENDPOINT=https://hf-mirror.com $PY -c "from huggingface_hub import snapshot_download as s; \
s('yuvalkirstain/PickScore_v1', local_dir='$D/models/PickScore_v1', allow_patterns=['*.json','*.txt','model.safetensors']); \
s('laion/CLIP-ViT-H-14-laion2B-s32B-b79K', local_dir='$D/models/CLIP-ViT-H-14-laion2B-s32B-b79K', allow_patterns=['*.json','*.txt']); \
s('xswu/HPSv2', local_dir='$D/models/HPSv2', allow_patterns=['HPS_v2.1_compressed.pt']); \
s('zai-org/ImageReward', local_dir='$D/models/ImageReward', allow_patterns=['ImageReward.pt','med_config.json']); \
s('google-bert/bert-base-uncased', local_dir='$D/models/bert-base-uncased', allow_patterns=['*.json','vocab.txt'])"
# ImageReward 的原始 BLIP 代码：解压官方 wheel（不安装）
curl -sL -o /tmp/ir.whl https://files.pythonhosted.org/packages/ea/df/b2e66a6f93494ac43d2cfb77475e0321e062b765ec35a368a07decf22a1d/image_reward-1.5-py3-none-any.whl
$PY -m zipfile -e /tmp/ir.whl $D/models/image_reward_src
# SPICE：CoreNLP 3.6.0 放进 pycocoevalcap 的 spice/lib（它自带的下载地址不通），Nashorn 放到 $D/models/nashorn
SL=$($PY -c 'import pycocoevalcap.spice as s, os; print(os.path.dirname(s.__file__))')/lib; MC=https://repo1.maven.org/maven2
(cd $SL && curl -sLO $MC/edu/stanford/nlp/stanford-corenlp/3.6.0/stanford-corenlp-3.6.0.jar \
         && curl -sLO $MC/edu/stanford/nlp/stanford-corenlp/3.6.0/stanford-corenlp-3.6.0-models.jar)
mkdir -p $D/models/nashorn && (cd $D/models/nashorn && curl -sLO $MC/org/openjdk/nashorn/nashorn-core/15.4/nashorn-core-15.4.jar && \
  for a in asm asm-commons asm-tree asm-util asm-analysis; do curl -sLO $MC/org/ow2/asm/$a/7.3.1/$a-7.3.1.jar; done)
# 开发集：BLIP 对照 + 4 个方案（每个 100 次调用），比较后选定 fewshot_sol
CUDA_VISIBLE_DEVICES=5 $PY baselines_local.py blip $D/coco_dev/items.jsonl $D/r2/captions_blip_dev.jsonl
for v in fewshot fewshot_sol multi5; do $PY run_caption_r2.py $v dev; done   # multi5 同时写出 multi5first
CUDA_VISIBLE_DEVICES=5 $PY analyze_round2.py caption dev
# test 只跑一次（冻结的方案），与第一轮 BLIP 描述比较；文生图偏好指标
$PY run_caption_r2.py fewshot_sol test
CUDA_VISIBLE_DEVICES=5 $PY analyze_round2.py caption test fewshot_sol
CUDA_VISIBLE_DEVICES=5 $PY t2i_rewards.py                 # ImageReward 官方示例自检
CUDA_VISIBLE_DEVICES=5 $PY analyze_round2.py t2i          # -> results/quality_3_round2.json
```

## 文件
| 文件 | 内容 |
|---|---|
| `harness_env.py` | 通过 Harness 引擎运行 DAG 的公共代码（注册 serving 和数据集、执行、读取节点输出） |
| `prepare_data.py` | 下载数据并按固定种子采样 |
| `run_asr.py` | 4a：语音 DAG 与 CER/WER 汇总（`--rescore` 只重跑评分节点，不再调用 ASR） |
| `prepare_asr_round2.py` | 4a 第二轮：下载全部 3 个分片，用种子 511142 抽 1000 句，匹配说话人编号 |
| `run_asr_round2.py` | 4a 第二轮：语音 DAG（含修复后的重试），并用首次转写重新评分得到“无修复”对照；输出按说话人统计和重试明细 |
| `results/asr_round2_aishell_*.json`、`results/asr_round2_aishell_*_per_utt.jsonl` | 第二轮汇总（含/不含修复两种口径、重试明细、按说话人）与逐句转写（含首次转写） |
| `run_caption.py` / `run_t2i.py` | 平台的图生文 / 文生图 DAG |
| `baselines_local.py` | BLIP / SD-Turbo 基线（本地 GPU） |
| `judge.py` | 1–5 分相关度评审、错配检查、二选一偏好 |
| `analyze.py` | pycocoevalcap 指标、CLIPScore、显著性检验 |
| `results/asr_*.json`、`results/asr_*_per_utt.jsonl` | ASR 汇总数字与逐句转写 |
| `results/relevance_4b.json`、`results/quality_3.json` | 4b 与 3 的汇总数字 |
| `prepare_round2.py` | 3 第二轮：Karpathy val 开发集 100 张、训练集风格示例 12 条 |
| `run_caption_r2.py` | 3 第二轮：COCO 风格描述 DAG（方案 fewshot / fewshot_sol / multi5 / rewrite） |
| `consensus.py` | multi5 方案的候选共识选择（CIDEr-D，训练集文档频率） |
| `analyze_round2.py` | 3 第二轮：开发集比较、test 比较（含 SPICE）、文生图偏好指标与显著性检验 |
| `t2i_rewards.py` | ImageReward / PickScore / HPS v2.1 打分（不依赖 torchvision / open_clip / timm） |
| `results/quality_3_round2.json` | 3 第二轮汇总：开发集各方案、test 成对检验、第一轮重算、文生图偏好指标 |
| `results/caption_r2_run_*.json`、`results/caption_samples_round2.json` | 第二轮描述的运行配置（含完整提示词）、节点转化率、示例 |
| `results/judge/*.jsonl` | 逐条评审分数与理由 |
| `results/caption_ours_run.json`、`results/t2i_ours_run.json`、`results/caption_samples.json` | 运行配置、各节点转化率、描述示例 |

## 环境与花费
- 新装的纯 Python 包（未加依赖，用 `uv pip install --no-deps`）：`pycocoevalcap==1.2`（计算 METEOR 需要服务器自带的 Java），`diffusers==0.35.2`（只用于 SD-Turbo 基线）。
- API 调用量（约）：ASR 1 205 次（含 5 次冒烟测试）；第二轮 ASR 2 014 次（gpt-transcribe 1 000 + 8 次重试，gpt-4o-mini-transcribe 1 000 + 6 次重试），另有冒烟测试 8 次、失败原因诊断约 50 次；gpt-image-2 出图 68 张；gpt-5.4-mini 约 380 次（描述 105、路由与改写约 136、ImageMatch 68 等）；gpt-5.6-sol 评审约 470 次。
- 指标 3 第二轮：未新装 Python 包。API 调用约 408 次：开发集 fewshot 105（含 5 次冒烟）、multi5 103（含 3 次冒烟）、fewshot_sol 100，test fewshot_sol 100；没有新的评审调用和出图。下载约 7.7 GB：PickScore 3.7 GB、HPS v2.1 1.9 GB、ImageReward 1.7 GB、CoreNLP 0.37 GB、COCO Karpathy train/val 标注 18 MB、开发集图片 17 MB、Nashorn/ASM 2.5 MB。GPU 用 GPU5，进程已结束。
- 下载约 4.5 GB（第二轮另下载 AISHELL-1 test 分片 2、3，约 0.73 GB，以及 0.8 MB 的说话人句表），放在 `/data/hrm/eval-data/modality_conversion_51114/`。
