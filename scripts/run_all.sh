#!/usr/bin/env bash
# Full pipeline for one scale: generate -> plan -> validate -> evaluate -> export.
set -euo pipefail
SCALE="${1:-starter}"
SEED="${2:-20261022}"
cd "$(dirname "$0")/.."
python -m src.generate --seed "$SEED" --scale "$SCALE" --out "data/$SCALE"
python -m src.plan --data "data/$SCALE"
python -m src.validate --data "data/$SCALE"
python -m src.evaluate --data "data/$SCALE"
if [[ "$SCALE" == "starter" ]]; then python -m src.export --data "data/$SCALE"; fi
python -m src.docs
