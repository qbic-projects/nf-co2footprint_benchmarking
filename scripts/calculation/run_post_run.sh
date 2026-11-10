#!/usr/bin/env bash
# Run nf-co2footprint postRun for all pipelines of one machine/version.
#
# Usage (from the repo root):
#   NXF_VER=26.04.9 scripts/calculation/run_post_run.sh <machine> <version> [plugin_id]
#   NXF_VER=26.04.9 scripts/calculation/run_post_run.sh ramses 4.9 nf-co2footprint@1.4.1
#
# Two variants per pipeline folder, written next to the raw files:
#   post_run/             TDP-based (tdp_per_core from machine_config.json)
#   post_run_linear_fit/  fitted linear CPU power model (cpu_power_model_linear)
#
# plugin_id defaults to the one in post_run.py. Nextflow 26.10.0 cannot run
# postRun with nf-co2footprint 1.4.1; use NXF_VER=26.04.9.
# MEASUREMENTS_DIR overrides out/measurements (e.g. for testing on a copy).
#
# To refit cpu_power_model_linear in machine_config.json from the turbostress
# files first (changes the config!):
#   uv run python -m scripts.calculation.post_run \
#       --ts_dir dependencies/ichnos/data/ts --machine <machine> \
#       --fit-cpu-model out/measurements/<machine>/machine_config.json

set -euo pipefail

[ $# -ge 2 ] || { sed -n '2,14p' "$0"; exit 1; }
machine="$1"
version="$2"
plugin_args=()
[ $# -ge 3 ] && plugin_args=(--plugin-id "$3")

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_ROOT"
MEAS="${MEASUREMENTS_DIR:-out/measurements}"
config="$MEAS/$machine/machine_config.json"

for pipeline_dir in "$MEAS/$machine/$version"/*/pipelines/*/; do
    pipeline_dir="${pipeline_dir%/}"
    [ -d "$pipeline_dir" ] || continue
    echo "=== $pipeline_dir: TDP ==="
    uv run python -m scripts.calculation.post_run \
        -i "$pipeline_dir" -o post_run -c "$config" "${plugin_args[@]}"
    echo "=== $pipeline_dir: linear fit ==="
    uv run python -m scripts.calculation.post_run \
        -i "$pipeline_dir" -o post_run_linear_fit -c "$config" \
        --fitted --model-key cpu_power_model_linear "${plugin_args[@]}"
done
echo "Done. Results are in post_run/ and post_run_linear_fit/ of each pipeline folder."
