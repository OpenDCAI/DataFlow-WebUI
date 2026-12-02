# 5.1.5.4 演示链路：视频转文本 → 摘要 → 生图

## 结论

在 harness 平台引擎（`DataFlowEngine`）上真实跑通了需求表 5.1.5.4 的示例链路
“视频转文本 → 摘要 → 生图”：

```
视频 → VideoCaptionGenerator（视频描述）→ PromptedGenerator（中文摘要/脚本）
     → SkillRouteImageGenerator（生图，gpt-image-2）→ GeneratedArtifactFilter（去掉没出图的行）
```

本条只做演示，不设量化指标。结论：**链路能端到端跑通**。两段视频都生成了与内容相符的描述、摘要和图片；
空视频行一直保留到生图，最后在过滤节点按设计被去掉。

## 新增能力（算子仓 DataFlow-KPS-2026）

| 算子 | 作用 | 主要参数 |
|---|---|---|
| `VideoCaptionGenerator` | 视频 → 文字描述。从每段视频均匀抽 8 帧，按时间顺序标号后放进**一次**多图请求，让视觉语言模型（VLM）描述场景、主体、动作和事件先后 | `vlm_serving`、`prompt`、`num_frames=8`、`native_video=False`；run：`input_video_key='video_path'`、`output_key='video_caption'` |
| `VideoQAGenerator` | 视频 + 问题 → 答案 | 同上，外加 `question_prompt`（含 `{question}`）和 `input_question_key='question'`，输出 `answer` |

- 抽帧复用 `dataflow/utils/multimodal_embedding.py` 中已有的抽帧函数（依次尝试 cv2 → av → ffmpeg 命令行；服务器上用的是 ffmpeg）。
- 视频为空、文件不存在或解不出帧的行，输出 None，这些行不会被删掉；模型服务报错时直接抛出异常。
- `native_video=True`：先把整段视频作为 `video_url` 发给模型，请求出错时退回抽帧。网关上实测
  **qwen3.8-flash 支持**（能读出测试视频里依次出现的数字 0、1、2）；**gemini-3.5-flash 不报错，但会忽略视频**
  （回答“NO VIDEO”），所以默认关闭。

## 运行设置

| 项 | 取值 |
|---|---|
| 视频描述模型 | `gpt-5.4-mini`（`APIVLMServing_openai`），每个视频抽 8 帧 |
| 摘要模型 | `gpt-5.4-mini`（`APILLMServing_request`），要求摘要不超过 80 字，可直接用作生图提示词 |
| 生图模型 | `gpt-image-2`（`SkillRouteImageGenerator`，先选生图技能再改写提示词） |
| 数据（3 行） | `v0`：之前 5.1.4 演示用 seedance 生成的 5 秒视频（柴犬追飞盘，854×480）；`testsrc`：ffmpeg 合成的 4 秒测试卡（彩条 + 计数数字，无版权问题）；`empty`：空路径，用来检验异常行的处理 |

## 结果（`results/chain_result.json`，第二次运行，耗时 94 秒）

| 节点 | 算子 | 状态 | 输入行数 | 输出行数 |
|---|---|---|---|---|
| caption | VideoCaptionGenerator | completed | 3 | 3（空视频行保留，值为 None） |
| summary | PromptedGenerator | completed | 3 | 3 |
| image | SkillRouteImageGenerator | completed | 3 | 3（空行没有出图） |
| keep | GeneratedArtifactFilter | completed | 3 | 2 |

样例（v0，seedance 柴犬视频）：

- 描述（节选）：“画面展现了一个阳光明媚的户外草地场景……出现一只棕红色与白色相间的犬只，外形类似柴犬……
  按照画面时间顺序，首先，犬只出现在画面左侧……目光注视着前方空中的白色飞盘……随后，犬只继续向前奔跑……”
- 摘要：“阳光明媚的公园草地上，一只棕红白相间的柴犬张嘴奔跑、奋力追逐右上方的白色飞盘，耳朵竖起，尾巴卷翘，
  绿树蓝天映衬出活泼欢快的瞬间。”
- 生图：技能 `creative_composition`。人工查看了生成的图片：柴犬在草地上跃起追白色飞盘，与视频内容一致。

## 局限（如实记录）

1. **网关偶尔会丢图**。第一次运行（保存在 `results/chain_result_run1.json`）中，seedance 视频的 8 帧都已正确抽出（单帧约 40KB），
   但模型回复“只看到 Frame 1/8…8/8 标注，没有画面”。同一批里的测试卡视频则 8 帧都看到了，计数“0,0,1,1,2,2,3,3”完全正确。
   第二次运行时，测试卡视频像是只看到了前两帧。用同一组帧单独重试时结果正常，所以判断是网关或上游偶发问题，
   与已知的“gemini 偶尔忽略图片”属于同一类现象。可行的改进：把多帧拼成一张宫格图，变成单图请求；或者检测到
   “看不到画面”这类回复时重试。
2. `PromptedGenerator` 没有去掉推理模型的 `<think>/<answer>` 包装。第一次运行时，摘要列带着这层包装，又原样传给了生图节点
   （第二次没有出现）。这是已有算子的问题，不在本任务改动范围内，建议在它的 `run` 里对回复调用 `final_answer`。
3. 只演示了 2 段视频，没有做质量统计（本条只要求演示）。

## 复现

```bash
ssh aplean-remote
source /data/hrm/claude-tmp/.mm_api_env          # 提供 MM_API_BASE / MM_API_KEY（不会写进任何文件）
cd /data/hrm/mm-df-harness/backend
/data/hrm/.venv-mm/bin/python ../evaluation/video_chain_5154/run_video_chain.py /data/hrm/claude-tmp/video5154/work [视频路径 ...]
```

不传视频路径时，默认使用 real_e2e 缓存中最新的 seedance 视频；测试卡视频和空行会自动加入。
每次运行约 2 次 VLM 调用、6～8 次聊天调用、2 次生图调用。
单元测试：`cd /data/hrm/DataFlow-KPS-2026 && /data/hrm/.venv-mm/bin/python -m pytest -q test/cpu_only/test_video_understanding.py`。
