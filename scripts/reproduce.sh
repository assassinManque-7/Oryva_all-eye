#!/usr/bin/env bash
# Generate (and plan) twice with the same seed, then compare row counts and
# SHA-256 checksums of every file. Writes reports/reproducibility.txt.
set -euo pipefail
SCALE="${1:-starter}"
SEED="${2:-20261022}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cd "$ROOT"

for run in a b; do
  python -m src.generate --seed "$SEED" --scale "$SCALE" --out "$TMP/$run" > /dev/null
  python -m src.plan --data "$TMP/$run" > /dev/null
done

REPORT="data/$SCALE/reports/reproducibility.txt"
mkdir -p "$(dirname "$REPORT")"
{
  echo "Reproducibility check: scale=$SCALE seed=$SEED"
  echo "file | rows_run_a | rows_run_b | sha256_run_a | match"
  fail=0
  while IFS= read -r f; do
    ra=$(python -c "import pandas as pd,sys;print(len(pd.read_csv(sys.argv[1],dtype=str)))" "$TMP/a/$f")
    rb=$(python -c "import pandas as pd,sys;print(len(pd.read_csv(sys.argv[1],dtype=str)))" "$TMP/b/$f")
    ha=$(sha256sum "$TMP/a/$f" | cut -d' ' -f1)
    hb=$(sha256sum "$TMP/b/$f" | cut -d' ' -f1)
    if [[ "$ha" == "$hb" && "$ra" == "$rb" ]]; then m=YES; else m=NO; fail=1; fi
    echo "$f | $ra | $rb | $ha | $m"
  done < <(cd "$TMP/a" && find . -name '*.csv*' | sed 's|^\./||' | sort)
  if [[ $fail -eq 0 ]]; then echo "RESULT: IDENTICAL"; else echo "RESULT: DIFFERENT"; fi
} | tee "$REPORT"
[[ $(tail -1 "$REPORT") == "RESULT: IDENTICAL" ]]
