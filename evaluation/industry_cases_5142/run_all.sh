#!/usr/bin/env bash
# 复现 5.1.4.2 的 12 个行业案例评测。需要环境里有 MM_API_BASE / MM_API_KEY。
# 每条命令都会从自己的结果文件续跑，所以外层循环会自动重跑遇到网关故障的案例。
# 顺序要求：10 个「需新写算子」案例先跑（F1 / T1 注册的算子源码会被保存下来），
#           2 个复用案例后跑（它们要把 F1 / T1 的算子预注册进算子库）。
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-/data/hrm/.venv-mm/bin/python}
MODEL=${MODEL:-gpt-5.6-sol}   # 评测当天网关的 gpt-5.4-mini tool-calling 路由故障，见 README「局限」
cd "$HERE/../../backend" || exit 1

# 第一批：10 个「需新写算子」案例，分三路并行（并发 3 ≤ 8）
for _ in 1 2 3; do
  "$PY" "$HERE/run_cases.py" --model "$MODEL" --cases F1,M1,G1,L1 --out "$HERE/results/raw_${MODEL}_A.jsonl" &
  "$PY" "$HERE/run_cases.py" --model "$MODEL" --cases E1,C1,I1 --out "$HERE/results/raw_${MODEL}_B.jsonl" &
  "$PY" "$HERE/run_cases.py" --model "$MODEL" --cases P1,T1,N1 --out "$HERE/results/raw_${MODEL}_C.jsonl" &
  wait
done

# 第二批：2 个复用案例（依赖 results/generated_ops.json 里 F1 / T1 已保存的算子源码）
for _ in 1 2 3; do
  "$PY" "$HERE/run_cases.py" --model "$MODEL" --cases F2,T2 --out "$HERE/results/raw_${MODEL}_R.jsonl"
done

"$PY" "$HERE/summarize.py"
