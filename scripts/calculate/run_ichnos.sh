#!/usr/bin/env bash
# Run ichnos emission calculations for all benchmark pipelines
# on the firefly machine (version 4.1 / standard).
#
# Usage:
#   ./run_ichnos.sh                         # all pipelines
#   ./run_ichnos.sh demo detaxizer          # specific pipelines
#   MODEL_NAMES="baseline" ./run_ichnos.sh  # different model(s)
#
# Machine configs (power models):
#   assets/node_config_ichnos.json  (node-level config)
#   assets/config.yaml              (base Ichnos config)
#
# To run on another machine:
#   MACHINE=ramses ./run_ichnos.sh

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
MACHINE="${MACHINE:-firefly}"
MODEL_NAMES="${MODEL_NAMES:-linear baseline minmax}"
PUE="${PUE:-1.0}"

pipelines=()
if [ $# -gt 0 ]; then
    pipelines=("$@")
fi

echo "--- ${MACHINE} / 4.1 / standard ---"
echo "Models: ${MODEL_NAMES}  PUE: ${PUE}"

cmd=(uv run python "$REPO_ROOT/scripts/calculate/ichnos.py" \
    --measurements-dir "$REPO_ROOT/out/measurements/${MACHINE}/4.1/standard/pipelines" \
    --model-names ${MODEL_NAMES} \
    --pue "${PUE}")

if [ ${#pipelines[@]} -gt 0 ]; then
    cmd+=(--pipelines "${pipelines[@]}")
fi

"${cmd[@]}"

echo "Done. Results written to ichnos_{model_name}/ inside each pipeline directory."
