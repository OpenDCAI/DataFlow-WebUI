# 多模态长链运行记录（5.1.5.4）

本文件记录一次完整的多模态长链执行，用于复核报告 3.13 节。

## 运行概况

| 项目 | 内容 |
|---|---|
| 链路 | `VideoCaptionGenerator` → `PromptedGenerator` → `SkillRouteImageGenerator` → `GeneratedArtifactFilter` |
| 状态 | completed |
| 端到端耗时 | 94 秒 |
| 描述模型 | `gpt-5.4-mini` |
| 摘要模型 | `gpt-5.4-mini` |
| 生图模型 | `gpt-image-2` |
| 输入样本 | 3（2 条视频 + 1 条无视频的校验样本） |
| 产出图像 | 2 |
| 原始记录 | `results/chain_result.json` |

## 节点执行明细

| 节点 | 算子 | 状态 | 输入 | 输出 | 转化率 |
|---|---|---|---|---|---|
| caption | `VideoCaptionGenerator` | completed | 3 | 3 | 100% |
| summary | `PromptedGenerator` | completed | 3 | 3 | 100% |
| image | `SkillRouteImageGenerator` | completed | 3 | 3 | 100% |
| keep | `GeneratedArtifactFilter` | completed | 3 | 2 | 66.7% |

末端节点剔除的 1 条为无视频路径的校验样本，符合链路设计。

## 样例产物

### 样例 1：户外草地视频

- 视频描述：画面为阳光明媚的户外草地，一只棕红与白色相间的柴犬奔跑追逐空中的白色飞盘，
  镜头按时间顺序记录助跑、跃起与飞盘位置变化。
- 摘要：阳光明媚的公园草地上，一只棕红白相间的柴犬张嘴奔跑、奋力追逐右上方的白色飞盘，
  耳朵竖起，尾巴卷翘，绿树蓝天映衬出活泼欢快的瞬间。
- 生成技能：`creative_composition`
- 产物：`results/images/v0.jpg`

### 样例 2：电视测试信号

- 视频描述：黑色背景上的彩色测试图案，中央圆形由竖排彩条组成，右侧为白色像素风数字，
  中下部有横向彩虹渐变色带并随时间移动。
- 摘要：黑色背景上的电视测试图案，中央巨大圆形由红、青、洋红、蓝、黄、绿竖条组成，
  右侧有白色像素风「0」，中下部横贯一条流动变化的彩虹渐变色带。
- 生成技能：`aesthetic_style`
- 产物：`results/images/testsrc.jpg`

## 复现

```bash
cd backend
export MM_API_BASE=<接口地址> MM_API_KEY=<密钥>
python ../evaluation/video_chain_5154/run_video_chain.py <工作目录> [视频路径 ...]
```

第一个参数为工作目录，其余参数为视频路径；省略时使用目录内默认的示例视频。
结果写入 `results/chain_result.json`。

## 文件

| 文件 | 内容 |
|---|---|
| `results/chain_result.json` | 本次运行的节点状态、计数、逐样本描述/摘要/技能/产物路径 |
| `results/chain_result_run1.json` | 同一条链路的另一次运行记录（253 秒） |
| `results/images/v0.jpg` | 样例 1 生成的图像 |
| `results/images/testsrc.jpg` | 样例 2 生成的图像 |
