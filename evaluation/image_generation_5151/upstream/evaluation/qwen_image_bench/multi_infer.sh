#!/usr/bin/env bash
# Run each input manifest on a separate GPU as long as a slot is available.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
model="${QWEN_JUDGE_MODEL:-Qwen/Qwen-Image-Bench}"
gpus="${NGPUS:-1}"
python_bin="${PYTHON:-python}"
if [[ $# -eq 0 || ! "$gpus" =~ ^[1-9][0-9]*$ ]]; then
    echo "Usage: NGPUS=2 bash $0 manifest1.jsonl [manifest2.jsonl ...]" >&2
    exit 2
fi
pids=()
failed=0
for input in "$@"; do
    gpu=${#pids[@]}
    CUDA_VISIBLE_DEVICES="$gpu" "$python_bin" "$root/evaluation/qwen_image_bench/judge.py" \
        --input "$input" --model "$model" --hf-bench-repo Qwen/Qwen-Image-Bench &
    pids+=("$!")
    if [[ ${#pids[@]} -eq "$gpus" ]]; then
        for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
        pids=()
    fi
done
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
exit "$failed"
