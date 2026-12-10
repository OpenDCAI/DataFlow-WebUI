#!/bin/bash
# Full reproduction of metric 5.1.1.1.4-5 (long-chain fusion). ~1.5 h wall time on the shared gateway.
# usage: bash run_all.sh [n=400] [work_name=work_full]
set -e
N=${1:-400}
W=${2:-work_full}
PY=/data/hrm/.venv-mm/bin/python
HERE=$(cd "$(dirname "$0")" && pwd)
DATA=${LCF_DATA:-/data/hrm/eval-data/long_chain_fusion_51114}
source /data/hrm/claude-tmp/.mm_api_env          # MM_API_BASE / MM_API_KEY (never print)
$PY "$HERE/prepare_data.py" "$N" 2026
(cd "$HERE/../../backend" && $PY "$HERE/run_pipeline.py" "$DATA/$W") > "$DATA/$W.log" 2>&1
$PY "$HERE/direct_vlm_reference.py" "$DATA/direct_vlm.jsonl" > "$DATA/direct_vlm.log" 2>&1
$PY "$HERE/analyze.py" "$DATA/$W" "$DATA/direct_vlm.jsonl"
