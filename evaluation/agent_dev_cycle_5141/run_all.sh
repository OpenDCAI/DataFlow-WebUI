#!/usr/bin/env bash
# Reproduce the 5.1.4.1 evaluation. Needs MM_API_BASE / MM_API_KEY in the environment.
# Each command resumes from its results file, so the loop simply re-runs tasks that hit
# gateway faults (those are not recorded as agent failures).
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-/data/hrm/.venv-mm/bin/python}
cd "$HERE/../../backend" || exit 1
for model in ${MODELS:-gpt-5.4-mini gpt-5.6-sol}; do
  for _ in 1 2 3 4 5; do
    "$PY" "$HERE/run_dev_cycle.py" --model "$model" --tasks R1,R2,R3,R4,R5,L1,L2,L3,L4,L5 --out "$HERE/results/raw_${model}_A.jsonl" &
    "$PY" "$HERE/run_dev_cycle.py" --model "$model" --tasks L6,C1,C2,C3,C4,N1,N2,N3,N4 --out "$HERE/results/raw_${model}_B.jsonl" &
    wait
  done
done
"$PY" "$HERE/summarize.py"
