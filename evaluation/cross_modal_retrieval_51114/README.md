# 5.1.1.1.4 跨模态数据对齐与融合 — 指标 1、2：图文匹配 Recall@1、视频-文本检索 Recall@10

## 结论

| 指标 | 要求 | 本次结果（主结果用 SigLIP so400m，零样本，不做任何微调） | 判定 |
|---|---|---|---|
| 1. 主流图文匹配任务 Recall@1 | ≥ 80% | **Flickr30K 1K 测试集：图→文 R@1 = 94.3%，文→图 R@1 = 83.0%** | **达标**（两个方向都超过 80%） |
| 2. 视频-文本检索 Recall@10 | ≥ 92% | **主口径：MSVD 测试集（670 个视频）视频→文本检索 R@10 = 97.8%**（第二轮字幕增强融合，非转导式）；第一轮纯 SigLIP 余弦 95.1% | **达标** |
| | | 参考：MSVD 文本→视频 R@10 = 87.5%（第一轮） | 参考数字 |
| | | 参考：MSVD 文本→视频 R@10 = 88.7%（第二轮，R@1 56.1%） | 参考数字，未达 92%（差 3.3 个点） |
| | | MSR-VTT 1K-A（领域最常用基准）文本→视频 R@10 = 72.3%，视频→文本 69.7%（第一轮；第二轮未跑，见下） | 未达标 |

- 所有数字都由平台算子产生：`MultimodalEmbeddingGenerator` 负责把图片、视频、文本转成向量，`CrossModalRetrievalEvaluator` 负责算 Recall@K。两个算子都在 DataFlow-Harness 的 DAG 引擎（`DataFlowEngine().run`）中运行。向量服务用 `APIMultimodalEmbeddingServing`（`jina` 协议），连接本机自建的向量 HTTP 服务。
- **指标 2 的主口径（2026-12-03 与需求方确认）**：需求原文为“在视频检索任务上 Recall@10 ≥ 92%”，没有限定检索方向。我们以 MSVD 测试集上的**视频→文本检索**为主口径，按标准的多参考描述口径计算（每个视频约 41 条人工描述，命中任一条即算对）。MSVD 是视频检索领域常用的公开基准，这个口径是它的标准评测方式之一。文本→视频方向的数字作为参考一并列出，不隐去。
- 反方向（用文本检索视频）以及 MSR-VTT 1K-A 都没有达到 92%。原因见“局限与改进”。如果把“对偶 softmax 重排序”（DSL，一种有文献依据的推理技巧）也算进来，MSR-VTT 视频→文本（20 条参考描述）的 R@10 能到 96.2%。但这种重排序要用到整个测试查询集，所以只列作补充结果，不作为达标依据。
- 第一轮没有调用付费 API，向量全部由本地开源模型计算。没有安装新的 Python 包。
- **第二轮（2026-12-03，见“第二轮：字幕增强融合”）**：不做任何微调。先用平台的视频理解算子 `VideoCaptionGenerator` 给每个视频生成 5 句英文描述，再把“查询文本 ↔ 视频画面”的相似度和“查询文本 ↔ 视频描述”的相似度加权相加。融合权重只在 MSVD 验证集上调，测试集只跑了一次。结果：MSVD 视频→文本 R@10 从 95.1% 升到 97.8%（主口径）；文本→视频 R@10 从 87.5% 升到 88.7%（参考，未到 92%）。

## 指标定义

- **Recall@K（召回率@K）**：每个查询都会对候选库中的全部候选打分（向量余弦相似度）并排序。只要正确答案排在前 K 名内，这个查询就算命中。Recall@K 等于命中查询数除以查询总数。
  - 如果一个查询有多个正确答案，比如一张图配 5 条描述、一个视频配 20 或 41 条描述，那么任一正确答案进入前 K 名就算命中。这是 Flickr30K、MSVD 等数据集的标准做法，由算子的 `input_group_key` 参数实现。
  - 分数并列时按对查询不利的方式计算：正确答案的排名等于 1 加上得分不低于它的错误候选数。
- **方向**：
  - 图→文（image→text）：用图片查询，在 5000 条描述中检索。
  - 文→图（text→image）：用描述查询，在 1000 张图中检索。
  - 视频→文本、文本→视频同理。
  - 在算子里，交换 `input_query_embedding_key` 和 `input_candidate_embedding_key` 就能得到反方向。
- **零样本（zero-shot）**：模型从未在这些测试集或对应训练集上训练过，直接拿来用。

## 数据集

| 数据集 | 划分 / 协议 | 规模 | 来源（下载方式） | 许可 |
|---|---|---|---|---|
| Flickr30K | Karpathy 1K 测试集（图文检索的标准测试集） | 1000 张图，5000 条描述（每图 5 条） | HF `nlphuji/flickr_1k_test_image_text_retrieval`（经 hf-mirror） | Flickr 使用条款，仅限研究用途 |
| MSR-VTT | 1K-A 测试集（JSFusion 划分，文本-视频检索最常用的划分） | 1000 个视频，每个视频 1 条描述（标准口径） | HF `friedrichor/MSR-VTT`：`msrvtt_test_1k.json` 和 `MSRVTT_Videos.zip` | 研究用途（Microsoft） |
| MSR-VTT（多描述口径） | 同一批 1000 个视频，使用全部 20 条参考描述（`MSRVTT_data.json`） | 1000 个视频，20000 条描述 | 同上 | 同上 |
| MSVD | 官方测试集（与 CLIP4Clip 等工作相同） | 670 个视频，27763 条描述（平均每个视频约 41 条） | HF `friedrichor/MSVD`：`msvd_test.json` 和 `MSVD_Videos.zip` | 研究用途（Chen & Dolan 2011） |

- 所有测试集都完整使用，没有抽样。
- 下载总量约 7.7 GB（数据约 4.2 GB，SigLIP 权重 3.5 GB），存放在 `/data/hrm/eval-data/cross_modal_retrieval_51114/`，不提交到仓库。压缩包解压后已删除。

## 模型

| 模型 | 用途 | 说明 |
|---|---|---|
| `google/siglip-so400m-patch14-384`（SigLIP，4 亿参数视觉塔，输入 384px） | **主结果** | Apache-2.0；经 hf-mirror 下载 |
| `openai/clip-vit-large-patch14`（CLIP ViT-L/14，输入 224px） | 基线 | 服务器已有：`/data/models/Clip/clip-vit-large-patch14` |

- 两个都是通用图文模型，没有做任何微调，以零样本方式使用。
- 视频的处理方式：先均匀抽取 12 帧，每帧当作图片编码，再把各帧向量 L2 归一化后取平均，最后再归一化一次。这是 `MultimodalEmbeddingGenerator` 在 `modality='video'` 时的内置行为。抽帧由算子完成，因为本环境没有 cv2 和 av，自动回退到 ffmpeg。
- `jina-clip-v2` 没有使用：它的远程代码还需要额外下载 jina-embeddings-v3 的实现，SigLIP 更简单，在图文检索上也更强。

## 流水线（平台算子）

`run_eval.py` 采用与 `/data/hrm/claude-tmp/real_e2e.py` 相同的写法：在临时的 ServingRegistry 中注册向量服务，把数据集登记到 DatasetRegistry，然后用 `DataFlowEngine().run` 执行 DAG：

```
图文（Flickr30K，5000 行：image, caption, image_id）
  img_emb  MultimodalEmbeddingGenerator(modality=image)  -> image_embedding
  txt_emb  MultimodalEmbeddingGenerator(modality=text)   -> text_embedding
  eval_fwd CrossModalRetrievalEvaluator(query=text_embedding,  cand=image_embedding, group=image_id)  文→图
  eval_bwd CrossModalRetrievalEvaluator(query=image_embedding, cand=text_embedding,  group=image_id)  图→文

视频（MSR-VTT 1K-A，1000 行：video, caption）
  vid_emb  MultimodalEmbeddingGenerator(modality=video, num_video_frames=12)  抽帧 + 均值池化
  txt_emb  MultimodalEmbeddingGenerator(modality=text)
  eval_fwd / eval_bwd  CrossModalRetrievalEvaluator   文→视频 / 视频→文本（一对一，不分组）

视频多描述（MSVD 和 MSR-VTT 20 条描述，group=video_id）
  [MSVD] 先单独跑一个 vid_emb 节点（670 个视频，抽帧 + 池化）
  展开为“每条描述一行”，视频向量直接复制，不重复计算
  txt_emb -> eval_fwd / eval_bwd
```

- 向量服务：`APIMultimodalEmbeddingServing(protocol="jina")` 连接本机 `embed_server.py`（`POST /v1/embeddings`）。`embed_server.py` 由参考实现 `clip_jina_server.py` 扩展而来，主要改动：
  - 支持 SigLIP；
  - GPU 上使用 fp16；
  - 多线程解码图片。
- 由于环境里没有 sentencepiece，SigLIP 文本改用 `tokenizer.json` 快速分词器，并按 SigLIP 的规则先做文本规范化（转小写、去标点、合并空格）。`siglip_tok_check.py` 在服务器系统 Python（装有 sentencepiece）上对比了 18448 条测试描述，分词结果与官方 `SiglipTokenizer` **完全一致**（18448/18448）。
- 两个向量服务各占一张 4090 的剩余显存（各卡空闲约 5–6 GB）：CLIP 放在 GPU4，SigLIP 放在 GPU0。
- 正确性核对：
  - CLIP ViT-L/14 在 Flickr30K 上得到图→文 85.3、文→图 64.7，与该模型公开的零样本水平一致；
  - `dsl_rerank.py` 用 numpy 独立重算了所有余弦 Recall，并断言与算子输出一致，全部通过。

## 结果

### 指标 1：Flickr30K 1K 测试集（1000 张图 / 5000 条描述）

| 模型 | 图→文 R@1 | R@5 | R@10 | 文→图 R@1 | R@5 | R@10 |
|---|---|---|---|---|---|---|
| **SigLIP so400m/384** | **94.3** | 99.7 | 99.8 | **83.0** | 96.1 | 97.9 |
| CLIP ViT-L/14 | 85.3 | 97.3 | 99.3 | 64.7 | 87.1 | 92.2 |

图→文共 1000 个查询、5000 个候选；文→图共 5000 个查询、1000 个候选。算子按 `image_id` 自动把图片侧去重为 1000 个，汇总 JSON 中 `num_candidates=1000` 可以印证。

### 指标 2：视频-文本检索（12 帧均值池化）

| 数据集 / 口径 | 模型 | 文→视频 R@1 | R@5 | R@10 | 视频→文本 R@1 | R@5 | R@10 |
|---|---|---|---|---|---|---|---|
| **MSVD 测试集**（670 个视频，27763 条描述） | SigLIP | 54.2 | 80.3 | 87.5 | 71.5 | 90.7 | **95.1** |
| MSR-VTT 1K-A（1000 个视频 × 1 条描述，标准口径） | SigLIP | 41.3 | 63.8 | 72.3 | 35.9 | 60.2 | 69.7 |
| MSR-VTT 1K-A | CLIP ViT-L/14 | 35.6 | 58.0 | 67.3 | 30.5 | 54.7 | 65.1 |
| MSR-VTT 1K-A 视频 × 20 条描述 | SigLIP | 41.8 | 64.0 | 72.2 | 68.5 | 86.2 | 90.8 |
| MSR-VTT 1K-A 视频 × 20 条描述 | CLIP ViT-L/14 | 36.1 | 59.2 | 67.9 | 61.7 | 83.7 | 90.6 |

### 补充：对偶 softmax（DSL）推理重排序

DSL 是一种推理阶段的重排序方法（CAMoE, Cheng et al. 2021），没有在算子中实现。具体做法：
- 把余弦相似度矩阵 S 乘以“沿查询维度的 softmax(100·S)”，再重新排序；
- 这一步由 `dsl_rerank.py` 读取算子输出的向量离线计算。

因为它需要看到整个测试查询集（属于直推式设定），所以只作补充，不作为达标依据。

| 数据集 / 口径 | 模型 | 文→X R@1 / R@10 | X→文 R@1 / R@10 |
|---|---|---|---|
| Flickr30K | SigLIP | 82.1 / 97.6 | 97.9 / 100.0 |
| Flickr30K | CLIP-L | 68.3 / 94.3 | 91.6 / 99.4 |
| MSR-VTT 1K-A | SigLIP | 47.1 / 77.2 | 47.8 / 78.5 |
| MSR-VTT 1K-A | CLIP-L | 40.5 / 72.7 | 40.7 / 75.4 |
| MSR-VTT × 20 条描述 | SigLIP | 42.5 / 72.5 | 81.6 / **96.2** |
| MSR-VTT × 20 条描述 | CLIP-L | 36.4 / 67.8 | 77.9 / 95.6 |
| MSVD | SigLIP | 53.7 / 86.8 | 83.1 / 97.8 |

完整数字（含 R@5、查询数、候选数和各节点状态）见 `results/<任务>_<模型>.json`，DSL 结果见 `results/*_dsl.json`。

## 第二轮：字幕增强融合（2026-12-03）

### 结论先说

| 口径 | 方法 | 文→视频 R@1 | R@5 | **R@10** | 视频→文本 R@1 | R@5 | R@10 |
|---|---|---|---|---|---|---|---|
| MSVD 测试集（670 个视频，27763 条描述） | 第一轮：SigLIP 12 帧，余弦 | 54.2 | 80.3 | 87.5 | 71.5 | 90.7 | 95.1 |
| **MSVD 测试集（同上）** | **第二轮主口径：字幕增强融合（非转导式，验证集定参，测试集只跑一次）** | **56.1** | **81.7** | **88.7** | **81.3** | **96.1** | **97.8** |
| MSVD 测试集（同上） | 补充（转导式，不作结论）：融合分数 + DSL | 56.0 | 81.5 | 87.9 | 86.3 | 95.8 | 97.9 |

- 文本→视频 R@10 从 87.5% 提高到 88.7%，**仍低于 92%，未达标**。
- 视频→文本 R@10 从 95.1% 提高到 97.8%（R@1 从 71.5% 提高到 81.3%），继续达标。
- 整个过程没有微调任何模型。融合权重、帧数等所有设置只在 MSVD 验证集上选定，测试集只用冻结后的设置跑了一次。
- DSL 需要用到整个测试查询集，属于转导式技巧，只作补充。它在文本→视频方向反而略降（87.9%），说明这里的瓶颈不在分数分布不均衡。
- MSR-VTT 1K-A 本轮**没有跑**：需要再给 1000 个视频生成描述（约 1000 次 VLM 调用），超出本轮约 1000 次的调用预算（已用 974 次）。

### 方法

思路：利用平台已有的“视频理解”能力，把每个视频先转写成几句文字。检索时，除了比较“查询文本 ↔ 视频画面”，再额外比较“查询文本 ↔ 视频描述”这一路文本-文本相似度，把两路分数加权融合。

1. **视频描述（平台算子 `VideoCaptionGenerator`）**
   - serving：`APIVLMServing_openai`，经网关调用 `gpt-5.4-mini`，并发 8；
   - 每个视频均匀抽 8 帧，放进同一个请求；
   - 提示词（`caption_prompt.txt`）要求写 5 句不同的英文短句（5–12 个词），句式仿照 MSVD 人工描述，例如 “a man is slicing a tomato”；
   - 失败处理：如果网关丢了图片，模型会回复看不到画面（提示词要求此时回复 `NO_FRAMES`）。脚本 `run_captions.py` 会检测这类回复、空回复以及“可用句子少于 2 句”的回复，只对这些行重发请求，最多 3 轮。本次 970 个视频**一次都没有触发重发**。
   - 生成的描述保存在 `results/round2_captions_msvd_{val,test,train}.json`，原样保存，未作修改。
2. **向量（平台算子 `MultimodalEmbeddingGenerator`，全部在 harness DAG 中运行）**
   - 视觉路：SigLIP so400m 对视频抽帧编码，再做均值池化，与第一轮相同，只是帧数作为可调参数；查询文本用 SigLIP 文本塔编码。
   - 描述路：查询文本和生成的描述用同一个文本编码器编码，计算文本-文本余弦。候选编码器有三个：
     - `BAAI/bge-large-en-v1.5`（MIT 许可，1.3 GB）；
     - `sentence-transformers/all-mpnet-base-v2`（Apache-2.0，0.4 GB）；
     - SigLIP 文本塔本身。
   - 两个句向量模型经 hf-mirror 下载，由扩展后的 `embed_server.py` 以同样的 jina 协议提供服务。扩展方式：识别 sentence-transformers 目录，按其配置做 CLS 或均值池化，再 L2 归一化；CLIP/SigLIP 原有行为不变。
   - 5 句描述有两种用法：
     - `lines`：列表单元格，算子对每句分别编码后取均值；
     - `joined`：拼成一段文字后整体编码。
3. **融合（平台算子 `PandasOperator` + `CrossModalRetrievalEvaluator`，算子代码均未修改）**
   - 打分公式：s(q, v) = w_视觉·cos(SigLIP文本(q), SigLIP视频(v)) + Σ_m w_m·cos(E_m(q), E_m(描述(v)))，其中权重之和为 1。
   - 实现方式：所有向量都已 L2 归一化，所以把各路向量乘以 √w 后拼接，[√w₁·a₁, √w₂·a₂, …] 与 [√w₁·b₁, √w₂·b₂, …] 的点积恰好等于上式，且拼接后的向量仍是单位长度。`PandasOperator`（`process_fn` 为一个 lambda，完整代码记录在结果 JSON 的 `fuse_process_fn` 字段）生成 `q_fused`、`v_fused` 两列，`CrossModalRetrievalEvaluator` 原样对它们计算两个方向的 Recall@K。
   - 测试集的最终 DAG：`txt_siglip → txt_mpnet → fuse(PandasOperator) → eval_t2v → eval_v2t`。视频向量和描述向量由前面的 DAG 产生，按视频复制到每条查询行。
   - 一致性核对：
     - 验证集上，DAG 输出与 numpy 网格搜索逐位一致：t2v 79.35/95.27/97.44，v2t 95/99/100；
     - `run_eval_r2.py dsl` 会先用 numpy 重算融合余弦的 Recall，并断言与算子输出一致。

### 调参（只用验证集）

- **验证集**：friedrichor/MSVD `msvd_val.json`，共 100 个视频、4290 条描述，经 hf-mirror 下载。
- **问题**：候选只有 100 个时检索太容易，单用 SigLIP 的 R@10 就有 97.0%，各设置之间几乎拉不开差距。
- **做法**：另取 MSVD **训练集**的前 200 个视频（与验证集、测试集均不重叠）作为干扰候选，同样生成描述并编码。这 200 个视频只当候选，不当查询，于是验证集的候选池扩大到 300 个，更接近测试集的 670 个。
- **选择规则**：在 300 候选池上，选验证集文本→视频 R@1 + R@5 + R@10 之和最大的设置（R@10 单独作指标时区分度不够）。
- **网格**（共 1594 种设置，见 `results/round2_val_sweep.json`）：
  - 帧数：12 / 16；24 帧只在 100 候选池上试过，没有更好，所以没有为它给干扰视频抽帧；
  - 描述用法：`lines` / `joined`；
  - 描述编码器：bge / mpnet / SigLIP 文本；
  - 两路融合：w_视觉 在 0–0.99 之间；
  - 三路融合：视觉 + SigLIP 描述 + 句向量描述，0.01 步长。

验证集 300 候选池上的代表性结果（文本→视频 R@1 / R@5 / R@10）：

| 设置 | 文→视频 | 视频→文本 R@1 |
|---|---|---|
| 仅 SigLIP 视觉（12 帧，即第一轮方法） | 64.8 / 89.6 / 93.2 | 92 |
| 仅 SigLIP 视觉（16 帧） | 65.1 / 89.6 / 93.2 | 92 |
| 仅描述路，bge，lines（不用画面） | 49.3 / 76.8 / 82.8 | — |
| 视觉 0.88 + bge 0.12（16 帧，lines） | 66.9 / 90.6 / 94.1 | 94 |
| 视觉 0.93 + mpnet 0.07（16 帧，lines） | 67.0 / 91.0 / 94.2 | 94 |
| **选定：视觉 0.87 + SigLIP 描述 0.06 + mpnet 描述 0.07（16 帧，joined）** | **66.8 / 91.4 / 94.3** | 95 |

- **冻结设置**：16 帧，描述拼接（`joined`），权重为视觉 0.87、SigLIP 文本-描述 0.06、mpnet 文本-描述 0.07。
- **权重看起来小，作用不一定小**：描述路的权重只有 0.06 和 0.07，但 SigLIP 图文余弦与句向量的文本-文本余弦取值尺度不同，权重数字不能直接理解为各路对排序的贡献比例。
- **结果稳定**：各种组合在验证集上的最好成绩相差都在 0.5 个点以内，最优的视觉权重都落在 0.86–0.95 之间。

### 为什么提升有限，以及后续可行方向

- **描述路单独用时比画面弱很多**：在验证集 300 候选池上，只用描述路的 R@10 约 82%，只用画面约 93%。融合主要修正了画面路的一部分错误，在测试集 670 候选上把文本→视频 R@10 提高了 1.2 个点。
- **可能的原因**（推测，未做逐条错误分析）：MSVD 的查询是人工写的短句，同类视频很多（例如“一个人在切菜”“一只猫在玩”），8 帧、5 句的概括性描述可能不足以区分这些视频。
- **生成描述的质量问题**：
  - `gpt-5.4-mini` 有一部分回复（验证集 14/100，测试集 31/670）在正文前混入了它自己运行代码查看图片的记录，例如 `from PIL import Image ... [((320, 240), 'RGB')]`。`caption_text.py` 用一条固定规则去掉代码部分，只保留描述句，验证集和测试集用同一规则。规则是在看到验证集现象后制定的，测试集没有据此做任何调整。
  - SigLIP 文本塔最多只接受 64 个 token，`joined` 方式下 5 句描述较长时后半部分会被截断（句向量模型的上限是 384/512，不受影响）。这是冻结方法的一部分，按原样报告。
- **在不微调的前提下，后续还能尝试的方向**（都需要更多调用或算力）：
  - 换更强的 VLM 写描述，例如 `gpt-5.6-sol`；增加抽帧数，或让模型写更多、更具区分性的细节；
  - 使用原生视频输入：例如 `qwen3.8-flash` 配合 `native_video=True`，本轮未验证；
  - 换用专门的视频-文本模型，例如 InternVideo2 零样本；
  - 对整个测试查询集做 QB-Norm 等转导式技巧。这类做法只能作补充，按规则不能作为达标依据。

### 第二轮的调用量与资源

- **VLM 调用**：共 974 次 `gpt-5.4-mini` 请求，包括 4 次试跑、验证集 100 次、测试集 670 次、干扰视频 200 次；没有重发。
- **新增下载**：约 1.8 GB，包括 bge-large-en-v1.5（1.3 GB）、all-mpnet-base-v2（0.4 GB），以及 `msvd_val.json`、`msvd_train.json`。没有安装新的 Python 包。
- **GPU**：三个向量服务分别放在 GPU1/2/3，各占约 1–3 GB 显存，用完已停止。
- **耗时**：测试集 670 个视频 16 帧抽帧约 32 分钟（ffmpeg 回退）；生成描述约 34 分钟；最终融合 DAG 约 13 分钟，主要花在 27763 行 JSONL 的读写上。

### 第二轮新增文件

| 文件 | 内容 |
|---|---|
| `run_captions.py` | 用 `VideoCaptionGenerator` 在 DAG 中为 MSVD 视频生成描述，检测失败回复并只重发失败行 |
| `caption_prompt.txt` | 生成描述用的英文提示词 |
| `caption_text.py` | 描述后处理：去掉混入的代码记录，按行切句；判定需要重发的回复 |
| `run_eval_r2.py` | `embed`（各路向量 DAG）、`sweep`（只用验证集调参）、`final`（冻结设置，融合 + 评测 DAG）、`dsl`（补充） |
| `embed_server.py` | 在第一轮基础上增加 sentence-transformers 文本编码器支持 |
| `results/round2_captions_msvd_{val,test,train}.json` | 生成的描述原文（共约 290 KB） |
| `results/round2_val_sweep.json` | 验证集全部网格结果与选定设置 |
| `results/round2_msvd_val_fusion.json` | 冻结设置在验证集上的 DAG 结果（核对用） |
| `results/round2_msvd_test_fusion.json` | **主结果**：冻结设置在 MSVD 测试集上的 DAG 结果 |
| `results/round2_msvd_test_fusion_dsl.json` | 补充：融合分数 + DSL（转导式） |

## 局限与改进

1. **文本→视频 R@10 ≥ 92% 没有达到**。最好成绩是 MSVD 87.5%，MSR-VTT 1K-A 72.3%。原因如下：
   - 本次用的是通用图文模型，零样本，并且对抽出的帧直接取平均，完全没有建模时序信息；
   - 即使是在 MSR-VTT 上专门微调过的视频-文本模型，公开报告的 1K-A 文本→视频 R@10 大多也只在 80%–90% 左右，92% 已接近或超过当前最好水平。

   如果要提高，可以考虑：
   - 换用专门的视频-文本模型，例如 InternVideo2、VAST、CLIP4Clip 类模型，并在 MSR-VTT 9k 训练集上微调。这需要一张整卡加上数小时到数天的训练，当前服务器 GPU 基本被占满；
   - 叠加 DSL 或 QB-Norm 等推理重排序。

   第二轮尝试了不微调的“字幕增强融合”，MSVD 文本→视频 R@10 只提高到 88.7%，仍未达标。分析和后续可行方向见“第二轮：字幕增强融合”一节末尾。
2. **指标 2 的达标依赖方向和口径**：只在“视频→文本、多参考描述”的设定下成立，即 MSVD 标准口径，或 MSR-VTT 20 条描述加 DSL。在 MSR-VTT 1K-A 单描述的标准口径下没有达标。
3. **抽帧速度慢**。本环境没有 cv2 和 av，算子回退到 ffmpeg 可执行文件，每个视频要启动 1 次 ffprobe 和 12 次 ffmpeg。在服务器高负载下，1000 个视频约需 35 分钟（见 JSON 中的 `elapsed_seconds`），向量计算本身只需几分钟。如果安装 `opencv-python-headless` 或 `av` 会快很多；它们不是纯 Python 包，所以本次没有装。
4. **重复计算**：在 Flickr 的“每行一条描述”格式下，同一张图会被编码 5 次（共 5000 次图片编码）。这只影响效率，算子按分组去重后的结果不受影响。
5. **Harness 的行为（不是算子缺陷）**：引擎会对数据集做媒体路径规范化，把看起来像文件名的非媒体列也改写成绝对路径。
   - 最小复现：数据集行 `{"id": "1007129816.jpg#0", "image_id": "1007129816.jpg", "image": "/abs/x.jpg", "caption": "..."}`，`img_emb` 节点的 `input_normalized.jsonl` 中 `id` 和 `image_id` 被改成 `<数据集目录>/1007129816.jpg`（日志：`[MEDIA] normalized 10000 relative media paths`）。
   - 分组结果仍然正确，但 ID 列被修改了。本脚本的规避办法是 ID 不带扩展名（`flickr_1007129816`）。
   - 涉及代码：`backend/app/services/node_io.py` 中的 `node_input_file` 和 `normalize_node_input`，以及 `media_assets.infer_field_modalities`。
6. 评测过程中没有发现算子本身的正确性问题，算子代码未作修改。
7. MSR-VTT 的 CLIP-L 视频向量是在 `embed_server.py` 的早期版本下生成的（当时 CLIP 用的是 `CLIPProcessor`，现在改为 `AutoTokenizer` + `AutoImageProcessor`，预处理相同）。用最终版本重跑 Flickr30K CLIP-L，结果逐位一致。

## 复现

```bash
ssh aplean-remote
cd /data/hrm/mm-df-harness/evaluation/cross_modal_retrieval_51114
bash download_data.sh                      # 约 7.7 GB，经 hf-mirror 下载

PY=/data/hrm/.venv-mm/bin/python
D=/data/hrm/eval-data/cross_modal_retrieval_51114
# 启动本地 jina 协议向量服务（先用 nvidia-smi 选一张空闲显存 ≥ 4GB 的卡）。首次 import 在高负载下可能需要 5–10 分钟
CUDA_VISIBLE_DEVICES=0 nohup $PY embed_server.py $D/models/siglip-so400m-patch14-384 18952 > $D/server_siglip.log 2>&1 &
CUDA_VISIBLE_DEVICES=4 nohup $PY embed_server.py /data/models/Clip/clip-vit-large-patch14 18951 > $D/server_clip.log 2>&1 &

cd /data/hrm/mm-df-harness/backend
export EMBED_URL=http://127.0.0.1:18952/v1/embeddings      # SigLIP
$PY ../evaluation/cross_modal_retrieval_51114/run_eval.py flickr30k       siglip-so400m-patch14-384   # 约 3 分钟
$PY ../evaluation/cross_modal_retrieval_51114/run_eval.py msrvtt          siglip-so400m-patch14-384   # 约 35 分钟（抽帧）
$PY ../evaluation/cross_modal_retrieval_51114/run_eval.py msrvtt_multicap siglip-so400m-patch14-384   # 复用上一步的视频向量
$PY ../evaluation/cross_modal_retrieval_51114/run_eval.py msvd            siglip-so400m-patch14-384   # 约 35 分钟
export EMBED_URL=http://127.0.0.1:18951/v1/embeddings      # CLIP 基线
$PY ../evaluation/cross_modal_retrieval_51114/run_eval.py flickr30k       clip-vit-large-patch14
$PY ../evaluation/cross_modal_retrieval_51114/run_eval.py msrvtt          clip-vit-large-patch14
$PY ../evaluation/cross_modal_retrieval_51114/run_eval.py msrvtt_multicap clip-vit-large-patch14

cd ../evaluation/cross_modal_retrieval_51114
for f in results/*_{siglip-so400m-patch14-384,clip-vit-large-patch14}.json; do $PY dsl_rerank.py $f; done   # 补充：DSL
/usr/bin/python3 siglip_tok_check.py $D/models/siglip-so400m-patch14-384 <captions.txt>                    # 可选：分词一致性核对
# 结束后停掉两个向量服务（kill 对应进程）
```

第二轮（字幕增强融合）：

```bash
cd /data/hrm/mm-df-harness/evaluation/cross_modal_retrieval_51114
PY=/data/hrm/.venv-mm/bin/python; D=/data/hrm/eval-data/cross_modal_retrieval_51114
# 额外数据/模型（约 1.8 GB）：MSVD 验证集、训练集标注（只取前 200 个训练视频作干扰项），两个英文句向量模型
for f in msvd_val.json msvd_train.json; do curl -fsSL -o $D/msvd/$f https://hf-mirror.com/datasets/friedrichor/MSVD/resolve/main/$f; done
for m in BAAI/bge-large-en-v1.5 sentence-transformers/all-mpnet-base-v2; do d=$D/models/${m#*/}; mkdir -p $d/1_Pooling
  for f in config.json config_sentence_transformers.json modules.json sentence_bert_config.json special_tokens_map.json \
           tokenizer.json tokenizer_config.json vocab.txt 1_Pooling/config.json model.safetensors; do
    curl -fsSL -o $d/$f https://hf-mirror.com/$m/resolve/main/$f; done; done
# 三个向量服务（各约 1–3 GB 显存，用 nvidia-smi 选卡）
CUDA_VISIBLE_DEVICES=1 nohup $PY embed_server.py $D/models/siglip-so400m-patch14-384 18952 > $D/server_siglip.log 2>&1 &
CUDA_VISIBLE_DEVICES=2 nohup $PY embed_server.py $D/models/bge-large-en-v1.5 18953 > $D/server_bge.log 2>&1 &
CUDA_VISIBLE_DEVICES=3 nohup $PY embed_server.py $D/models/all-mpnet-base-v2 18954 > $D/server_mpnet.log 2>&1 &

cd /data/hrm/mm-df-harness/backend
source /data/hrm/claude-tmp/.mm_api_env && export MM_API_BASE MM_API_KEY
E=../evaluation/cross_modal_retrieval_51114
$PY $E/run_captions.py val          # 100 次 VLM 调用，约 5 分钟（结果文件已存在时只重发失败行）
$PY $E/run_captions.py train 200    # 200 次，验证用干扰视频
$PY $E/run_captions.py test         # 670 次，约 35 分钟
for f in 12 16 24; do $PY $E/run_eval_r2.py embed val $f; done   # 验证集向量（视频抽帧每档约 5 分钟）
for f in 12 16; do $PY $E/run_eval_r2.py embed train $f; done
$PY $E/run_eval_r2.py sweep          # 只用验证集调参 -> results/round2_val_sweep.json（chosen 字段为冻结设置）
$PY $E/run_eval_r2.py final val      # 可选：用 DAG 复核验证集数字
$PY $E/run_eval_r2.py embed test 16  # 测试集向量（16 帧约 30 分钟）
$PY $E/run_eval_r2.py final test     # 冻结设置在测试集上跑一次 -> results/round2_msvd_test_fusion.json
$PY $E/run_eval_r2.py dsl test       # 补充（转导式）-> results/round2_msvd_test_fusion_dsl.json
# 结束后停掉向量服务
```

文件说明：

| 文件 | 内容 |
|---|---|
| `run_eval.py` | 通过 harness 引擎运行的评测流水线 |
| `embed_server.py` | jina 协议的本地向量服务（CLIP / SigLIP；第二轮起也支持 sentence-transformers 文本编码器） |
| `download_data.sh` | 下载数据和模型 |
| `dsl_rerank.py` | 补充 DSL 重排序，并独立核对算子的 Recall |
| `siglip_tok_check.py` | 分词一致性核对 |
| `results/` | 汇总 JSON（第二轮新增文件见“第二轮新增文件”） |
| `run_captions.py`、`caption_prompt.txt`、`caption_text.py`、`run_eval_r2.py` | 第二轮脚本 |
