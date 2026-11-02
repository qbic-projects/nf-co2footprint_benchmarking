#!/usr/bin/env bash
# Run nf-co2footprint postRun for all benchmark pipelines on all machines.
#
# Two variants per pipeline:
#   post_run               -- TDP-based (tdp_per_core from machine_config.json)
#   post_run_linear_fit    -- linear polynomial (cpu_power_model_linear)
#
# Machine configs:
#   out/measurements/firefly/machine_config.json
#   out/measurements/ramses/machine_config.json
#
# Machine configs are maintained manually; cpu_power_model_linear is updated
# automatically from turbostress files each time this script runs (raw fit,
# no proportional-idle redistribution -- see fit_cpu_power_model in post_run.py).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FIREFLY_CONFIG="$REPO_ROOT/out/measurements/firefly/machine_config.json"
RAMSES_CONFIG="$REPO_ROOT/out/measurements/ramses/machine_config.json"
TS_DIR="$REPO_ROOT/dependencies/ichnos/data/ts"

echo "--- regenerating cpu_power_model_linear in machine configs ---"
uv run python "$REPO_ROOT/scripts/calculation/post_run.py" \
    --ts_dir "$TS_DIR" --machine firefly \
    --fit-cpu-model "$FIREFLY_CONFIG"

uv run python "$REPO_ROOT/scripts/calculation/post_run.py" \
    --ts_dir "$TS_DIR" --machine ramses \
    --fit-cpu-model "$RAMSES_CONFIG"

# Full reprocessing (TDP + linear fit) for a pipeline directory.
run_post_run() {
    local base="$1"
    local config="$2"
    shift 2
    local pipelines=("$@")

    for pipeline in "${pipelines[@]}"; do
        echo "=== $pipeline: TDP run ==="
        uv run python "$REPO_ROOT/scripts/calculation/post_run.py" \
            -i "$base/$pipeline" \
            -o post_run \
            -c "$config"

        echo "=== $pipeline: linear fit run ==="
        uv run python "$REPO_ROOT/scripts/calculation/post_run.py" \
            -i "$base/$pipeline" \
            -o post_run_linear_fit \
            -c "$config" \
            --fitted --model-key cpu_power_model_linear
    done
}

# Linear-fit-only reprocessing (TDP results are unaffected by a
# cpu_power_model_linear change, so there's no need to regenerate them).
run_post_run_linear_only() {
    local base="$1"
    local config="$2"
    shift 2
    local pipelines=("$@")

    for pipeline in "${pipelines[@]}"; do
        echo "=== $pipeline: linear fit run ==="
        uv run python "$REPO_ROOT/scripts/calculation/post_run.py" \
            -i "$base/$pipeline" \
            -o post_run_linear_fit \
            -c "$config" \
            --fitted --model-key cpu_power_model_linear
    done
}

echo "--- firefly / 4.2 / standard (linear fit only) ---"
run_post_run_linear_only \
    "$REPO_ROOT/out/measurements/firefly/4.2/standard/pipelines" \
    "$FIREFLY_CONFIG" \
    demo detaxizer taxprofiler

echo "--- ramses / standard (linear fit only) ---"
run_post_run_linear_only \
    "$REPO_ROOT/out/measurements/ramses/4.1/standard/pipelines" \
    "$RAMSES_CONFIG" \
    demo detaxizer taxprofiler

echo "--- ramses / heavy (linear fit only) ---"
run_post_run_linear_only \
    "$REPO_ROOT/out/measurements/ramses/4.1/heavy/pipelines" \
    "$RAMSES_CONFIG" \
    rnaseq

echo "--- firefly / 4.3 / standard (linear fit only) ---"
run_post_run_linear_only \
    "$REPO_ROOT/out/measurements/firefly/4.3/standard/pipelines" \
    "$FIREFLY_CONFIG" \
    demo detaxizer taxprofiler

echo "--- ramses / 4.3 / heavy (linear fit only) ---"
run_post_run_linear_only \
    "$REPO_ROOT/out/measurements/ramses/4.3/heavy/pipelines" \
    "$RAMSES_CONFIG" \
    rnaseq

echo "--- ramses / 4.4 / heavy (linear fit only) ---"
run_post_run_linear_only \
    "$REPO_ROOT/out/measurements/ramses/4.4/heavy/pipelines" \
    "$RAMSES_CONFIG" \
    rnaseq

echo "--- ramses / 4.6 / parallel-2 ---"
run_post_run \
    "$REPO_ROOT/out/measurements/ramses/4.6/parallel-2/pipelines" \
    "$RAMSES_CONFIG" \
    taxprofiler

echo "--- ramses / 4.6 / parallel-3 ---"
run_post_run \
    "$REPO_ROOT/out/measurements/ramses/4.6/parallel-3/pipelines" \
    "$RAMSES_CONFIG" \
    taxprofiler

echo "--- ramses / 4.6 / parallel-4 ---"
run_post_run \
    "$REPO_ROOT/out/measurements/ramses/4.6/parallel-4/pipelines" \
    "$RAMSES_CONFIG" \
    taxprofiler

echo "Done. Results written to post_run/ and post_run_linear_fit/ inside each pipeline directory."
