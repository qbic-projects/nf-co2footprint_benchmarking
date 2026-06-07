#!/usr/bin/env bash
# Run nf-co2footprint postRun for all benchmark pipelines on all machines.
#
# Four variants per pipeline:
#   post_run               -- TDP-based (tdp_per_core from machine_config.json)
#   post_run_linear_fit    -- linear polynomial (cpu_power_model_linear)
#   post_run_quadratic_fit -- quadratic polynomial (cpu_power_model_quadratic)
#   post_run_static_to_TDP -- line from p_static/core at 0% to TDP at 100% (cpu_power_model_static_tdp)
#
# Machine configs:
#   out/measurements/firefly/4.1/machine_config.json
#   out/measurements/firefly/4.2/machine_config.json
#   out/measurements/ramses/4.1/machine_config.json
#
# Machine configs are maintained manually; cpu_power_model_* keys are updated
# automatically from turbostress files each time this script runs.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FIREFLY_CONFIG="$REPO_ROOT/out/measurements/firefly/machine_config.json"
RAMSES_CONFIG="$REPO_ROOT/out/measurements/ramses/machine_config.json"
TS_DIR="$REPO_ROOT/dependencies/ichnos/data/ts"

echo "--- regenerating cpu_power_model_* in machine configs ---"
# uv run python "$REPO_ROOT/scripts/calculate/post_run.py" \
#     --ts_dir "$TS_DIR" --machine firefly \
#     --fit-cpu-model "$FIREFLY_CONFIG"

uv run python "$REPO_ROOT/scripts/calculate/post_run.py" \
    --ts_dir "$TS_DIR" --machine firefly \
    --fit-cpu-model "$FIREFLY_CONFIG"

# uv run python "$REPO_ROOT/scripts/calculate/post_run.py" \
#     --ts_dir "$TS_DIR" --machine ramses \
#     --fit-cpu-model "$RAMSES_CONFIG"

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
            --fitted --model-key cpu_power_model_linear

        echo "=== $pipeline: quadratic fit run ==="
        uv run python "$REPO_ROOT/scripts/calculate/post_run.py" \
            -i "$base/$pipeline" \
            -o post_run_quadratic_fit \
            -c "$config" \
            --fitted --model-key cpu_power_model_quadratic

        echo "=== $pipeline: static-to-TDP run ==="
        uv run python "$REPO_ROOT/scripts/calculate/post_run.py" \
            -i "$base/$pipeline" \
            -o post_run_static_to_TDP \
            -c "$config" \
            --fitted --model-key cpu_power_model_static_tdp
    done
}

# echo "--- firefly / 4.1 / standard ---"
# run_post_run \
#     "$REPO_ROOT/out/measurements/firefly/4.1/standard/pipelines" \
#     "$FIREFLY_CONFIG" \
#     demo detaxizer taxprofiler

echo "--- firefly / 4.2 / standard ---"
run_post_run \
    "$REPO_ROOT/out/measurements/firefly/4.2/standard/pipelines" \
    "$FIREFLY_CONFIG" \
    demo detaxizer taxprofiler

# echo "--- ramses / standard ---"
# run_post_run \
#     "$REPO_ROOT/out/measurements/ramses/4.1/standard/pipelines" \
#     "$RAMSES_CONFIG" \
#     demo detaxizer taxprofiler

# echo "--- ramses / heavy ---"
# run_post_run \
#     "$REPO_ROOT/out/measurements/ramses/4.1/heavy/pipelines" \
#     "$RAMSES_CONFIG" \
#     rnaseq

# echo "--- ramses / parallel (TDP only) ---"
# for pipeline in demo taxprofiler; do
#     dir="$REPO_ROOT/out/measurements/ramses/4.1/parallel/pipelines/$pipeline"
#     [ -d "$dir" ] || { echo "Skipping $pipeline (not found)"; continue; }
#     echo "=== $pipeline: TDP run ==="
#     uv run python "$REPO_ROOT/scripts/calculate/post_run.py" \
#         -i "$dir" \
#         -o post_run \
#         -c "$RAMSES_CONFIG"
# done

# echo "--- ramses / parallel-2 (TDP only) ---"
# for pipeline in demo taxprofiler; do
#     dir="$REPO_ROOT/out/measurements/ramses/4.1/parallel-2/pipelines/$pipeline"
#     [ -d "$dir" ] || { echo "Skipping $pipeline (not found)"; continue; }
#     echo "=== $pipeline: TDP run ==="
#     uv run python "$REPO_ROOT/scripts/calculate/post_run.py" \
#         -i "$dir" \
#         -o post_run \
#         -c "$RAMSES_CONFIG"
# done

echo "Done. Results written to post_run/, post_run_linear_fit/, post_run_quadratic_fit/, post_run_static_to_TDP/ inside each pipeline directory."
