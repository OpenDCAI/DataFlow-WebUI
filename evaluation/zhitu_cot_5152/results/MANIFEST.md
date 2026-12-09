# 未收入仓库的大文件

以下文件是本次评测的逐样本产物，体积大，不放进仓库。SHA256 与体积可用于核对收到的
`ZhiTu-Eval-Final.zip`（117,466,359 字节）。

| 文件 | 体积（字节） | SHA256 |
|---|---:|---|
| `output/base.predictions.jsonl` | 392,254,056 | `97b48a2bd3faa7de3e0353d08ed017ea5958acc177ff7ea579232bfb92262e4d` |
| `output/base.scores.jsonl` | 20,944,052 | `1430d651abf064a0766106af0c4f91809f442a37f454f3ae8f6302a11273a454` |
| `output/zhitu.predictions.jsonl` | 162,520,909 | `6aa65b669ebd89daf60bb491c8d79bd8b3130346f9a56675c58b52bc47a19479` |
| `output/zhitu.scores.jsonl` | 9,622,601 | `d22449ea4ab0e67f02e2e976fbf4079e1d48013c990a5a473158dd0c518f0996` |

`base.predictions.jsonl` 是基模 22,964 条原始回答，`*.scores.jsonl` 是逐题判分结果。

`results/evaluation_protocol.sha256` 对应 `upstream/metadata/evaluation_protocol.json`，
用于确认评测口径文件未被改动。
