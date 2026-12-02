# 5.1.1.1.4 指标 (3) 生成质量、(4) 模态互转：评测报告

本目录对应需求 **5.1.1.1.4 跨模态数据对齐与融合** 的两项指标：

- **(3) 生成质量**：在图文生成 / 描述任务上，自动评估指标显著优于主流基线。
- **(4) 模态互转**：语音转写识别错误率 ≤ 5%；图生文 / 文生图相关度 ≥ 4/5。

所有被测系统都通过 DataFlow-Harness 的 DAG 引擎（`DataFlowEngine().run`）调用 DataFlow 算子运行，不是直接调模型 API。评测日期 2026-12-02。

## 结论

| 指标 | 要求 | 结果 | 是否达标 |
|---|---|---|---|
| 4a 语音转写错误率（中文，AISHELL-1 test 400 句） | ≤ 5% | **CER 4.85%**（openai/gpt-transcribe，95% 置信区间 3.6%–6.3%）；gpt-4o-mini-transcribe 为 5.34% | **达标**（gpt-transcribe）；点估计在线下，但置信区间跨过 5%，余量较小 |
| 4a 语音转写错误率（英文，LibriSpeech test-clean 200 句，补充） | ≤ 5% | **WER 2.09%**（gpt-transcribe）/ 2.74%（gpt-4o-mini-transcribe） | **达标** |
| 4b 文生图相关度（PartiPrompts 66 条） | ≥ 4/5 | **平均 4.94 / 5**，98.5% 的图片 ≥ 4 分 | **达标** |
| 4b 图生文相关度（COCO 100 张图） | ≥ 4/5 | **平均 4.79 / 5**，98% 的描述 ≥ 4 分 | **达标** |
| 3 生成质量（图像描述，对比 BLIP） | 自动指标显著优于主流基线 | CLIPScore、RefCLIPScore、METEOR **显著更高**（p < 0.001）；CIDEr 持平或略低；BLEU-4、ROUGE-L 低于 BLIP | **部分达标**：语义类指标达标，n-gram 指标未达标（原因见第 3 节） |
| 3 生成质量（文生图，对比 SD-Turbo） | 同上 | VLM 评审相关度 4.94 vs 3.86，**显著更高**（p < 10⁻⁷）；CLIPScore 27.4 vs 27.1，无显著差异 | **部分达标**：评审打分达标，CLIPScore 区分不出差异 |

判分模型的可靠性：故意错配的图文对（35 对）全部被打 1 分（只有一对打 2 分），说明它不会对图文不符的样本给高分。

---

## 1. 指标 4a：语音转写错误率 ≤ 5%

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
```

## 文件
| 文件 | 内容 |
|---|---|
| `harness_env.py` | 通过 Harness 引擎运行 DAG 的公共代码（注册 serving 和数据集、执行、读取节点输出） |
| `prepare_data.py` | 下载数据并按固定种子采样 |
| `run_asr.py` | 4a：语音 DAG 与 CER/WER 汇总（`--rescore` 只重跑评分节点，不再调用 ASR） |
| `run_caption.py` / `run_t2i.py` | 平台的图生文 / 文生图 DAG |
| `baselines_local.py` | BLIP / SD-Turbo 基线（本地 GPU） |
| `judge.py` | 1–5 分相关度评审、错配检查、二选一偏好 |
| `analyze.py` | pycocoevalcap 指标、CLIPScore、显著性检验 |
| `results/asr_*.json`、`results/asr_*_per_utt.jsonl` | ASR 汇总数字与逐句转写 |
| `results/relevance_4b.json`、`results/quality_3.json` | 4b 与 3 的汇总数字 |
| `results/judge/*.jsonl` | 逐条评审分数与理由 |
| `results/caption_ours_run.json`、`results/t2i_ours_run.json`、`results/caption_samples.json` | 运行配置、各节点转化率、描述示例 |

## 环境与花费
- 新装的纯 Python 包（未加依赖，用 `uv pip install --no-deps`）：`pycocoevalcap==1.2`（计算 METEOR 需要服务器自带的 Java），`diffusers==0.35.2`（只用于 SD-Turbo 基线）。
- API 调用量（约）：ASR 1 205 次（含 5 次冒烟测试）；gpt-image-2 出图 68 张；gpt-5.4-mini 约 380 次（描述 105、路由与改写约 136、ImageMatch 68 等）；gpt-5.6-sol 评审约 470 次。
- 下载约 4.5 GB，放在 `/data/hrm/eval-data/modality_conversion_51114/`。
