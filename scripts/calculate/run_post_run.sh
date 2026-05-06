#!/usr/bin/env bash
# Run nf-co2footprint postRun for all benchmark pipelines on all machines.
#
# Two variants per pipeline:
#   post_run            — TDP-based (tdp_per_core from machine_config.json)
#   post_run_linear_fit — linear polynomial fitted from turbostress readings
#                         (stored in machine_config.json)
#
# Machine configs:
#   out/measurements/firefly/machine_config.json
#   out/measurements/ramses/machine_config.json
#
# To regenerate a machine config (refit linear model from turbostress files):
#   uv run python scripts/calculate/post_run.py \
#       --ts_dir dependencies/ichnos/data/ts --machine firefly \
#       --tdp 10.83333333 --logical_cores 12 --memory_gb 128 \
#       --write-config out/measurements/firefly/machine_config.json
#
#   uv run python scripts/calculate/post_run.py \
#       --ts_dir dependencies/ichnos/data/ts --machine ramses \
#       --tdp 7.03125 --logical_cores 64 --memory_gb 128 \
#       --write-config out/measurements/ramses/machine_config.json

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FIREFLY_CONFIG="$REPO_ROOT/out/measurements/firefly/machine_config.json"
RAMSES_CONFIG="$REPO_ROOT/out/measurements/ramses/machine_config.json"

run_post_run() {
    local base="$1"
    local config="$2"
    shift 2
    local pipelines=("$@")

    for pipeline in "${pipelines[@]}"; do
        echo "=== $pipeline: TDP run ==="
        uv run python "$REPO_ROOT/scripts/calculate/post_run.py" \
            -i "$base/$pipeline" \
            -o post_run \
            -c "$config"

        echo "=== $pipeline: linear fit run ==="
        uv run python "$REPO_ROOT/scripts/calculate/post_run.py" \
            -i "$base/$pipeline" \
            -o post_run_linear_fit \
            -c "$config" \
            --fitted
    done
}

echo "--- firefly / standard ---"
run_post_run \
    "$REPO_ROOT/out/measurements/firefly/4.1/standard/pipelines" \
    "$FIREFLY_CONFIG" \
    demo detaxizer taxprofiler

echo "--- ramses / standard ---"
run_post_run \
    "$REPO_ROOT/out/measurements/ramses/4.1/standard/pipelines" \
    "$RAMSES_CONFIG" \
    demo detaxizer taxprofiler

echo "--- ramses / heavy ---"
run_post_run \
    "$REPO_ROOT/out/measurements/ramses/4.1/heavy/pipelines" \
    "$RAMSES_CONFIG" \
    rnaseq

echo "Done. Results written to post_run/ and post_run_linear_fit/ inside each pipeline directory."
