#!/usr/bin/env bash
# Reproduce the 5.1.4.3 evaluation. Needs MM_API_BASE / MM_API_KEY in the environment.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-/data/hrm/.venv-mm/bin/python}
cd "$HERE/../../backend" || exit 1
"$PY" "$HERE/verify_cases.py"                      # bases pass, broken cases fail
for _ in 1 2 3 4 5; do                             # resumes; re-runs cases hit by gateway faults
  "$PY" "$HERE/run_self_repair.py" --model gpt-5.4-mini --out "$HERE/results/raw_gpt-5.4-mini.jsonl"
done
# optional: stronger model on the same cases
[ -n "${WITH_STRONG:-}" ] && "$PY" "$HERE/run_self_repair.py" --model gpt-5.6-sol --out "$HERE/results/raw_gpt-5.6-sol.jsonl"
"$PY" "$HERE/recheck.py" "$HERE"/results/raw_*.jsonl   # re-judge stored outputs with the current checkers
"$PY" "$HERE/summarize.py"
