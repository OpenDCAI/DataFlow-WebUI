# 5.1.5.3 音频与文本互相转化 — 语音识别评测（CER / WER）

本目录对应需求 **5.1.5.3 音频与文本互相转化** 中的转写错误率评测部分：
在公开语音基准上运行平台的语音处理流水线，统计字符错误率（CER）与词错误率（WER）。

| 文件 | 内容 |
|---|---|
| `run_hf_benchmark.py` | 评测入口：下载 / 读取评测基准、抽取音频、跑流水线、汇总 CER/WER |
| `README.md` | 本文件 |
| `README.en.md` | English version |

原始音频语料与评测基准**不随本仓库提供**，按协议在 Hugging Face 上授权交付，版本标识见第四节。

---

## 结论

| 指标 | 要求 | 本次结果 | 判定 |
|---|---|---:|---|
| 中文 CER | < 4% | **3.7998%**（15,927 / 419,154 字符） | 达标 |
| 整体 CER | < 4% | **2.5639%**（22,997 / 896,950 字符） | 达标 |
| 英文 WER | 参考 | 3.7543%（4,186 / 111,499 词） | 参考 |
| 方言子集 CER | 辅助指标 | 1.1271% | 参考 |

> 三项主指标由 `speech_bench` 评测基准（44.9224 小时、19,590 条音频处理记录、
> 27,484 个 ASR 片段、36,628 条来源参考）在 `Qwen3-ASR-1.7B` 上测得。
> 数字出处：验收报告 3.12 节；汇总文件在 `speech_bench` 交付仓库内。

---

## 指标定义

- **CER（字符错误率）**：把识别结果与参考文本按字符对齐，
  `CER = (替换 + 删除 + 插入) / 参考字符数`。
  中文以字符为单位，这是 AISHELL 等中文基准的标准算法。
- **WER（词错误率）**：同上，但统计单位为词，用于英文。
- **整体 CER**：把所有录音的错误数与参考数分别累加后再相除，
  即**字符加权微平均**，不是各录音错误率的算术平均。
  长录音的权重大于短录音，这与语料的实际构成一致。
- **两种口径**：
  - `basic`：原始文本直接比对。
  - `normalized`：先做文本规范化（去标点、全半角统一、数字写法、繁转简）再比对。
    报告主口径使用 normalized。

---

## 数据组织

评测基准按来源划分为 11 个数据集，脚本对每个数据集使用固定的输入策略：

| 数据集 | 语言 | 识别范围 | 切分策略 |
|---|---|---|---|
| `aishell1` | 中文 | 整段音频 | 保留原句 |
| `childmandarin_test` | 中文 | 整段音频 | 保留原句 |
| `kespeech_mandarin` | 中文 | 整段音频 | 保留原句 |
| `kespeech_dialect` | 中文（8 类官话子方言） | 整段音频 | 保留原句 |
| `aishell4` | 中文（远场会议） | 整段音频 | 按停顿切分 |
| `magicdata_ramc` | 中文（自然对话） | 整段音频 | 按停顿切分 |
| `seniortalk_test` | 中文（老年自然对话） | 整段音频 | 按停顿切分 |
| `alimeeting_near` | 中文（会议近场个人音轨） | 目标说话人 | 按停顿切分 |
| `ami_official_test` | 英文（会议） | 目标说话人 | 按停顿切分 |
| `librispeech_test-clean` | 英文（有声书朗读） | 整段音频 | 保留原句 |
| `librispeech_test-other` | 英文（有声书朗读） | 整段音频 | 保留原句 |

`recognition_scope` 与 `segmentation` 两项写在脚本的 `POLICIES` 常量里，可直接查阅。

**多参考支持**：一条录音可挂多条参考（不同标注版本或不同音轨）。
每个参考带自己的采样区间（`start_sample` / `end_sample`），评测时按区间落到对应片段。

---

## 评测基准的数据格式

交付包采用 `source-asr-reference-v1` schema，主要文件：

| 文件 | 内容 |
|---|---|
| `asr.jsonl` | 主清单：音频引用、预处理参数、时间基准、转写片段、来源参考、评分块 |
| `units.jsonl` | 统计单位与 `selected_seconds`（时长以此为准，避免重复计时） |
| `audio_manifest.jsonl` | 音频标识、SHA-256、采样率、声道、帧数、格式 |
| `audio_archive_index.jsonl` | 音频 → 归档路径的映射 |
| `archive_manifest.jsonl`、`checksums.json` | 完整性校验 |
| `human_review_records.json` | 人工复核记录 |
| `audio_archives/` | 音频归档（TAR） |

通过 `audio_id`、`record_id`、`segment_id` 与 `scoring_blocks` 把音频、转写、参考与评分记录连接起来。

**脚本在读取时做了严格校验**（`validate_release`），任何一项不满足都会直接报错而不是继续跑：

- schema 版本必须是当前版本；
- 音频路径必须是相对路径，且不能含 `..` 或反斜杠（防目录穿越）；
- 音频 SHA-256 必须是 64 位十六进制，解包后**逐字节校验**，不匹配即删除并报错；
- 采样率、声道、帧数必须是正整数；
- 时间基准必须是 `normalized_input_16k`；
- 参考区间必须落在合法范围内。

这是为了保证"跑出来的 CER 确实对应交付的那份音频"，而不是错位后的数据。

---

## 识别配置

| 项目 | 配置 |
|---|---|
| 模型 | `Qwen3-ASR-1.7B`（默认；可用 `--model-name` 换成其他服务端接受的模型） |
| 输入格式 | 统一重采样为 16 kHz 单声道 PCM |
| 声道处理 | 单声道直选 / 指定声道选取 / ffmpeg 下混，按交付元数据决定 |
| 长录音 | 按音频或 VAD 停顿切分后逐段识别 |
| 异常输出 | 超长输出以重复惩罚 1.1 重试一次（仅 `qwen` 协议） |
| 响应协议 | `qwen`（剥离 ASR 前缀、支持重复惩罚重试）或 `plain`（OpenAI 风格） |

---

## 运行方式

### 前置条件

1. 配置两个环境变量（**只用环境变量，不写入任何文件**）：
   - `DF_ASR_API_URL`：ASR 转写接口地址
   - `DF_ASR_API_KEY`：接口密钥（无鉴权的本地服务可设为 `local`）
2. `ffmpeg`、`ffprobe` 在 `PATH` 中。
3. Python 依赖：`pip install huggingface_hub`（仅在 HF 模式需要）。
4. 被测流水线 `SpeechBenchmarkPipeline`
   位于多模态算子仓 **DataFlow-KPS-2026**（`dataflow` 包内，
   路径 `dataflow/statics/pipelines/api_pipelines/core_speech_benchmark_pipeline.py`），
   需先安装该包并保证可 import。

> 脚本只调用已部署的 ASR 服务，**不会自行加载模型**。模型名必须与服务端一致。

### 方式 1：本地交付包，单条录音

```bash
python run_hf_benchmark.py \
  --local-package-root /path/to/benchmark_unified \
  --dataset aishell1 --limit 1 \
  --output-dir ./benchmark_runs/local_aishell1_one \
  --run-label aishell1-local-one
```

### 方式 2：本地交付包，AISHELL1 全量

省略 `--limit` 即处理该数据集全部录音。

```bash
python run_hf_benchmark.py \
  --local-package-root /path/to/benchmark_unified \
  --dataset aishell1 \
  --output-dir ./benchmark_runs/local_aishell1_full \
  --run-label aishell1-local-full
```

### 方式 3：从 Hugging Face 下载，单条录音

```bash
python run_hf_benchmark.py \
  --repo-id CoreSpeech/speech_bench \
  --dataset aishell1 --limit 1 \
  --output-dir ./benchmark_runs/hf_aishell1_one \
  --run-label aishell1-hf-one
```

### 方式 4：从 Hugging Face 下载，全部 11 个数据集

```bash
run_id=$(date +%Y%m%d_%H%M%S)
for dataset in aishell1 aishell4 alimeeting_near ami_official_test childmandarin_test \
               kespeech_dialect kespeech_mandarin librispeech_test-clean \
               librispeech_test-other magicdata_ramc seniortalk_test; do
  python run_hf_benchmark.py \
    --repo-id CoreSpeech/speech_bench \
    --dataset "$dataset" \
    --output-dir "./benchmark_runs/hf_${run_id}_${dataset}" \
    --run-label "Qwen3-ASR-${dataset}" || break
done
```

> **注意**：即使加 `--limit 1`，HF 模式也会下载该数据集对应的完整 TAR，然后只解出所选录音。
> 全量音频归档约 6.4 GB。

### 输出

每次运行产生一个目录（目录必须不存在，脚本不会覆盖已有结果）：

| 文件 | 内容 |
|---|---|
| `cer_summary.json` | 总体指标：数据集、划分、模型名、协议、语言、revision、逐项 S/D/I 计数与比率 |
| `cer_per_recording.jsonl` | 每条录音的详细得分 |
| `inputs/benchmark.jsonl` | 送入流水线的输入（可逐条核对） |
| `audio_root/` | 解出的音频 |
| 流水线输出目录 | 各节点中间产物，路径记录在 `cer_summary.json` |

`cer_summary.json` 里会记录 `resolved_revision`（HF 仓库的实际 commit SHA），
所以任何一次运行都能回溯到具体的数据版本。

---

## 结果复核

只核查数字、不重跑识别：

```bash
python - <<'PY'
import json
s = json.load(open("benchmark_runs/<run>/cer_summary.json"))
for variant in ("basic", "normalized"):
    cer = s["metrics"][variant]["cer"]
    print(variant, f"CER={cer['rate']*100:.4f}%",
          f"({cer['errors']}/{cer['reference_units']})")
PY
```

逐条核查：`cer_per_recording.jsonl` 中每条记录都带 `substitutions`、`deletions`、
`insertions`、`errors`、`reference_units`，可用 Excel 或 pandas 直接透视复算。

---

## 交付清单

| 资产 | 仓库 | revision | 内容 |
|---|---|---|---|
| 核心音文语料（一） | `CoreSpeech/Speech_dataset` | `01d4f10487f00d2df833e5145049586514383209` | 82.4720 小时，授权交付 |
| 核心音文语料（二） | `CoreSpeech/Speech_dataset_2` | `245d8250e78499c7a36d5acad33d795811cee831` | 934.5076 小时，授权访问 |
| 语音评测基准 | `CoreSpeech/speech_bench` | `5228fec36dea8bd7dd89779ad0d7de139d5e6650` | 44.9224 小时 |

核心语料合计 **1,016.9797 小时**，来自 12 个公开语料：
Emilia、KeSpeech、ChildMandarin、DuplexConv、MagicData-RAMC、SeniorTalk、AliMeeting、
AISHELL-4、LibriSpeech、GLOBE、AMI、ICSI。

语言构成：中文 778.96 小时（76.60%），英文 238.02 小时（23.40%）；
场景构成：单人 708.81 小时（69.70%），对话 125.07 小时（12.30%），会议 183.10 小时（18.00%）。

> 时长按 `selected_seconds` 与唯一会话时间线汇总：
> 重复处理记录、切分片段、同一会话的多声道都不重复计时。

---

## 局限与说明

- **语料与基准不在本仓库**：均为授权数据，需按上表 revision 从 Hugging Face 获取，无法随代码分发。
- **模型为外部服务**：`Qwen3-ASR-1.7B` 通过 HTTP 接口调用，不在本仓库内，
  因此重跑需要自备可用的 ASR 服务。
- **模型名须与服务端一致**：`--model-name` 只是请求里带的标识，脚本不会校验服务端实际加载的模型。
  `cer_summary.json` 里的 `model_name` 是**声明值**，不是探测值。
- **方言覆盖**：核心库纳入 50.0086 小时 KeSpeech，覆盖 8 类官话子方言；
  评测基准中的方言子集 CER 为 1.1271%，样本量较小，仅作辅助参考。
- **复现差异**：ASR 服务若更新模型版本或解码参数，结果会有波动。
  已归档的结果对应交付时的服务状态，作为证据固定保存。
