# Evaluation of Energy Measurements for Nextflow Pipeline Runs

This repository contains tools and notebooks to **record, summarize, and evaluate**
energy consumption and CO2 emissions for Nextflow pipelines executed on remote
workstations.

The main benchmarking workflow combines four measurement sources:

- **wall-plug power** from a Voltcraft SEM6000 wattmeter
- **CPU package energy** from RAPL / `perf stat`
- **task-level estimates** from the `nf-co2footprint` plugin
- **post hoc estimates** from Ichnos based on Nextflow execution traces

## Installation

```bash
git clone https://github.com/qbic-projects/EnergyMeasurements.git
cd EnergyMeasurements
git submodule update --init --recursive
uv sync
```

## Benchmarking

To run a benchmark on a remote workstation via SSH:

1. Install `sshpass` if you do not want to use `--auto_login`.
2. Create a `.env` file in the repository root:

   ```text
   BENCHMARKING_ADDRESS = myserver.xyz
   BENCHMARKING_USER    = user
   BENCHMARKING_SSHPASS = /path/to/sshpass
   ```

3. Define an experiment file, for example [assets/experiments.yaml](assets/experiments.yaml).
4. Enable Bluetooth to connect to the SEM6000 wattmeter (or set `testing: True` for dry runs).
5. Run:

   ```bash
   uv run python benchmark.py --experiments assets/experiments.yaml
   ```

The script connects to the remote workstation, records three background/idle
measurements, executes all pipeline repetitions, copies raw output to `out/`,
runs Ichnos, and generates combined TSV summaries.

## Experiment File

Available top-level parameters:

```yaml
testing: <True/False>        # skip wattmeter and idle waits
version: <version>
out_dir: <output directory>
server_name: <machine label>
device_address: <SEM6000 hardware address>
remote_nextflow_home: <directory containing the nextflow executable>
remote_run_dir: <remote run directory>
measure_background: <True/False>
background_name: <background label>
background_cmd: <command executed during background recording>
general:                     # settings inherited by all runs
runs:                        # list of concrete benchmark runs
```

Common run-level settings:

```yaml
run_name: <name>
steps: ["run", "ichnos", "summary", "plot"]   # default
pipeline_default: <dict>
pipeline_runs: <list of pipeline definitions>
repetitions: <number of repetitions per pipeline>
parallel_runs: <number of parallel workflow instances>
pull_state: "pull" | "drop" | "inspect"
use_plugin: <True/False>
config_additions: <string appended to nextflow.config>
cores: <number of physical cores>
threads: <number of logical threads>
force: <True/False>
```

Pipeline definitions: [assets/pipelines.yaml](assets/pipelines.yaml).
Nextflow plugin/trace config: [assets/nextflow.config](assets/nextflow.config).

## Output Layout

```text
out/
├── benchmarking.log
├── metadata_<timestamp>.tsv
└── measurements/
    └── <machine>/
        ├── machine_config.json
        ├── rapl/                          # machine-level background measurements
        └── <version>/
            └── <run_name>/
                ├── background/
                │   └── <background_name>/
                ├── pipelines/
                │   └── <pipeline_name>/
                └── summaries/
```

## Generated Raw Files

### Background files (`background/<background_name>/`)

- `wattmeter_<timestamp>.tsv` — SEM6000 wall-plug readings during idle recording
- `rapl_<timestamp>.txt` — RAPL / `perf stat` output during idle recording; contains
  `energy-pkg` and, where exposed by the hardware, `energy-cores` and `energy-ram`.
  Per-counter baseline averages are subtracted from the corresponding workflow counters.

### Pipeline files (`pipelines/<pipeline_name>/`)

- `wattmeter_<pipeline>_<timestamp>.tsv` — raw 0.5 s wall-plug time series
- `rapl_energy_<timestamp>.txt` — RAPL / `perf stat` output; always contains
  `energy-pkg`, optionally `energy-cores` and `energy-ram` if exposed by hardware
- `execution_trace_<timestamp>.txt` — raw Nextflow execution trace
- `co2footprint_trace_<timestamp>.txt` — task-level `nf-co2footprint` output
- `co2footprint_data_<timestamp>.yaml` — detailed `nf-co2footprint` session data
- `ichnos_baseline/`, `ichnos_linear/`, `ichnos_minmax/` — Ichnos output folders,
  each containing `ichnos_<timestamp>-summary.txt`, `-detailed-summary.txt`, `-trace.csv`
- `post_run/`, `post_run_linear_fit/`, `post_run_quadratic_fit/`, `post_run_static_to_TDP/` —
  post-run re-estimation results (JSON provenance files per execution trace)

## Summary Files

Summary files are written to `summaries/` inside each run directory. Each row
corresponds to **one workflow repetition** (or one parallel batch — see
[Parallel Run Handling](#parallel-run-handling) below).

All summary files share these metadata columns:

| Column | Meaning |
|--------|---------|
| `observation_method` | Source label, e.g. `"Watt-Meter"`, `"RAPL (perf stats)"`, `"nf-co2footprint (linear TDP)"` |
| `run` | Benchmark run name |
| `machine` | Machine label |
| `pipeline` | Workflow name |
| `timestamp` | Local Europe/Berlin timestamp of the measurement file |
| `num_parallel` | Number of concurrent instances in the batch (1 for sequential runs) |

---

### `summary_wattmeter_runs.tsv`

Source: `wattmeter_<pipeline>_<timestamp>.tsv` — raw 0.5 s power readings in mW.
Baseline power from background wattmeter files is subtracted.

| Column | How computed |
|--------|-------------|
| `start`, `end` | First and last timestamp in the TSV, converted to local time |
| `runtime[s]` | `end − start` in seconds |
| `energy_consumption[Wh]` | `Σ((power_W − background_W) × 0.5 s) ÷ 3600` — **background-subtracted** |
| `total_energy_consumption[Wh]` | Same without background subtraction |
| `avg_power[W]` | Mean of `(power_W − background_W)` |
| `avg_total_power[W]` | Mean of raw `power_W` |
| `avg_current[A]` / `avg_voltage[V]` | Mean current / voltage |

---

### `summary_rapl_runs.tsv`

Source: `rapl_energy_<timestamp>.txt` — `perf stat` or turbostat. `energy-pkg` is
always present; `energy-cores` and `energy-ram` appear when exposed by the hardware.
Each counter has its own background baseline subtracted independently.

| Column | How computed |
|--------|-------------|
| `runtime[s]` | From `"X seconds time elapsed"` (perf) or intervals × 0.5 s (turbostat) |
| `energy_consumption[Wh]` | `(pkg_joules − background_rapl_W × runtime) ÷ 3600` — **background-subtracted** `energy-pkg` |
| `total_energy_consumption[Wh]` | `pkg_joules ÷ 3600` — raw `energy-pkg` |
| `avg_power[W]` | `pkg_joules ÷ runtime` |
| `energy_consumption cores[Wh]` | Background-subtracted `energy-cores`; `NaN` if not exposed |
| `total_energy_consumption cores[Wh]` | Raw `energy-cores`; `NaN` if not exposed |
| `avg_power_cores[W]` | `cores_joules ÷ runtime`; `NaN` if not exposed |
| `energy_consumption memory[Wh]` | Background-subtracted `energy-ram` (DRAM); `NaN` if not exposed |
| `total_energy_consumption memory[Wh]` | Raw `energy-ram`; `NaN` if not exposed |
| `avg_power_memory[W]` | `ram_joules ÷ runtime`; `NaN` if not exposed |

---

### `summary_plugin_runs.tsv`

Source: `co2footprint_trace_<timestamp>.txt` — task-level nf-co2footprint output,
**summed across all tasks**. No hardware baseline subtracted.

| Column | How computed |
|--------|-------------|
| `runtime[s]` | Sum of per-task `realtime` in seconds — **not** wall-clock workflow duration |
| `energy_consumption CPU[Wh]` | Sum of per-task `raw_energy_processor` |
| `energy_consumption memory[Wh]` | Sum of per-task `raw_energy_memory` |
| `energy_consumption[Wh]` | CPU + memory |
| `total_energy_consumption[Wh]` | Same as above |
| `CO2e[g]` | Sum of per-task CO₂e |
| `powerdraw_cpu[W]` | TDP-per-core value used (from first task row) |

---

### `summary_session_runs.tsv`

Source: `co2footprint_data_<timestamp>.yaml` — nf-co2footprint session-level summary
written during the live run. All values are read directly from the file; not recomputed.

| Column | Source field | Notes |
|--------|-------------|-------|
| `runtime[s]` | `realtime` | Wall-clock run duration |
| `duration[s]` | `duration` | Submit-to-complete span |
| `cpu_usage[%]` | `cpuUsage` | Sum of all task `%cpu` |
| `cpus` | `cpus` | Sum of requested CPUs across all tasks |
| `memory[GB]` | `memory` | Sum of requested memory across all tasks |
| `peak_rss[GB]` | `peak_rss` | Maximum concurrent RSS (high-water mark); for parallel batches: **max** across instances |
| `peak_vmem[GB]` | `peak_vmem` | Same for virtual memory |
| `read[GB]` / `write[GB]` | `read_bytes` / `write_bytes` | Total I/O |
| `energy_consumption CPU[Wh]` | `rawEnergyProcessor` | Plugin CPU energy estimate |
| `energy_consumption memory[Wh]` | `rawEnergyMemory` | Plugin memory energy estimate |
| `energy_consumption[Wh]` | `energy` | CPU + memory |
| `powerdraw_cpu[W]` | `powerdrawCPU` | TDP per core used |
| `CO2e[g]` | `co2e` | Operational CO₂e |
| `carbon_intensity[gCO2e/kWh]` | `ci` | Carbon intensity used |

---

### `summary_session_post_run_runs.tsv` / `…_linear_fit_…` / `…_quadratic_fit_…` / `…_static_to_TDP_…`

Source: `post_run*/co2footprint_data_<timestamp>.json` — JSON files written by
`post_run.py`. The original YAML files are **never modified**. Column set is
identical to `summary_session_runs.tsv`, but energy values reflect the alternative
power model:

| Variant | CPU power model |
|---------|----------------|
| `post_run` | `tdp_per_core` — flat TDP per core |
| `post_run_linear_fit` | `cpu_power_model_linear` — linear polynomial from turbostress |
| `post_run_quadratic_fit` | `cpu_power_model_quadratic` — quadratic polynomial |
| `post_run_static_to_TDP` | `cpu_power_model_static_tdp` — static power at 0% to TDP at 100% |

Per-task energy is computed as:
```
coreUsage          = task_%cpu / 100 / task_cpus   # per-core utilisation [0–1]
power_per_core [W] = model(coreUsage)
task_cpu_energy    = runtime_h × task_cpus × power_per_core
```

---

### `summary_plugin_post_run_runs.tsv` / `…_linear_fit_…` / etc.

Source: task-level plugin trace from the corresponding `post_run*/` folder.
Column definitions identical to `summary_plugin_runs.tsv`.

---

### `summary_ichnos_baseline_runs.tsv` / `…_linear_…` / `…_minmax_…`

Source: `ichnos_<model>/<timestamp>-summary.txt`. No hardware baseline subtracted.

| Column | How computed |
|--------|-------------|
| `power_model` | `baseline`, `linear`, or `minmax` |
| `energy_consumption CPU[Wh]` | `Energy Consumption (inc. PUE)` × 1000 (kWh → Wh) |
| `energy_consumption memory[Wh]` | `Task Memory Energy Consumption (inc. PUE)` × 1000 |
| `energy_consumption[Wh]` / `total_energy_consumption[Wh]` | CPU + memory |
| `CO2e[g]` | Operational carbon emissions |
| `embodied_CO2e[g]` | Embodied carbon emissions |

---

### `summary_execution_trace_runs.tsv`

Source: `execution_trace_<timestamp>.txt` — Nextflow task-level trace.

| Column | How computed |
|--------|-------------|
| `runtime[s]` | `Σ(realtime) ÷ 1000` |
| `duration[s]` | `Σ(duration) ÷ 1000` |
| `misc_time[s]` | `duration − runtime` — scheduling overhead |
| `read[GB]` / `write[GB]` | `Σ(bytes) ÷ 10⁹` |
| `cpu_time[CPUh]` | `Σ(cpus × realtime) × ms→h` — total allocated CPU-time |
| `cpu_usage_time[CPUh]` | `Σ(%cpu/100 × realtime) × ms→h` — total used CPU-time |
| `mem_time[GBh]` | `Σ(memory × realtime) × ms→h ÷ 10⁹` — total allocated memory-time |
| `peak_rss_time[GBh]` | `Σ(peak_rss × realtime) × ms→h ÷ 10⁹` — total used memory-time |
| `cpus_concurrent` | Time-weighted mean of concurrently allocated CPUs |
| `cpu_usage_concurrent[CPUs]` | Time-weighted mean of concurrently used CPUs |
| `memory_concurrent[GB]` | Time-weighted mean of concurrently allocated memory |
| `peak_rss_concurrent[GB]` | Time-weighted mean of concurrent RSS |

`_time` columns are independent of machine parallelism (work done regardless of
concurrency). `_concurrent` columns depend on it — computed via a sweep-line
algorithm tracking the running sum of resources at each instant.

---

## Regenerating Summaries

```bash
# All runs for a version
uv run python -m scripts.summarize.summaries -d out/measurements/ramses/4.1 -m ramses

# Single run directory
uv run python -m scripts.summarize.summaries -p out/measurements/ramses/4.1/standard -m ramses
```

For each `post_run*/` subdirectory found inside a pipeline folder, the script also
produces the corresponding `summary_plugin_post_run_*_runs.tsv` and
`summary_session_post_run_*_runs.tsv` files.

## Parallel Run Handling

Run directories whose name contains `parallel` (e.g. `parallel-2`, `parallel-3`)
are treated as concurrent workflow instances rather than sequential repetitions.

Files within each pipeline directory are grouped into **parallel batches** by
timestamp proximity: consecutive files with a gap of ≤1 s form one batch.
Each batch produces **one row** in every summary table.

Within a batch, numeric columns are aggregated as follows:

| Summary | Aggregation |
|---------|-------------|
| `summary_wattmeter_runs.tsv`, `summary_rapl_runs.tsv` | **mean** — shared measurement window |
| all plugin, session, Ichnos, and execution trace summaries | **sum** — per-instance values are additive |

**Special columns always reduced with max:** `runtime[s]`, `peak_rss[GB]`,
`peak_vmem[GB]` — summing these across concurrent instances would overcount.

## Post-Run Re-estimation

`post_run.py` re-runs `nf-co2footprint:postRun` on stored execution traces with an
alternative CPU power model. Four variants are available: TDP-per-core, linear fit,
quadratic fit, static-to-TDP.

### Machine config (`out/measurements/<machine>/machine_config.json`)

```json
{
    "tdp_per_core": <W per logical core>,
    "logical_cores": <total logical CPU cores>,
    "memory_gb": <total RAM in GB>,
    "cpu_power_model_linear":     "{coreUsage -> <slope>*coreUsage + <intercept>}",
    "cpu_power_model_quadratic":  "{coreUsage -> <a>*coreUsage**2 + <b>*coreUsage + <c>}",
    "cpu_power_model_static_tdp": "{coreUsage -> <static> + <slope>*coreUsage}"
}
```

`tdp_per_core`, `logical_cores`, and `memory_gb` are maintained manually.
The `cpu_power_model_*` closures are fitted automatically from turbostress data:

```bash
uv run python scripts/calculate/post_run.py \
    --ts_dir dependencies/ichnos/data/ts --machine ramses \
    --fit-cpu-model out/measurements/ramses/machine_config.json
```

### Running post-run re-estimation

```bash
# TDP mode
uv run python scripts/calculate/post_run.py \
    -i out/measurements/ramses/4.1/standard/pipelines/taxprofiler \
    -o post_run -c out/measurements/ramses/machine_config.json

# Linear fit mode
uv run python scripts/calculate/post_run.py \
    -i out/measurements/ramses/4.1/standard/pipelines/taxprofiler \
    -o post_run_linear_fit -c out/measurements/ramses/machine_config.json \
    --fitted --model-key cpu_power_model_linear
```

See [scripts/calculate/run_post_run.sh](scripts/calculate/run_post_run.sh) for a
script that runs all four variants across all machines and run directories.

## Main Scripts

| Script | Purpose |
|--------|---------|
| [benchmark.py](benchmark.py) | Main benchmark orchestrator |
| [scripts/measure/measuring.py](scripts/measure/measuring.py) | Remote execution and measurement runner |
| [scripts/measure/Recorder.py](scripts/measure/Recorder.py) | SEM6000 recording logic |
| [scripts/calculate/ichnos.py](scripts/calculate/ichnos.py) | Run Ichnos on collected execution traces |
| [scripts/calculate/post_run.py](scripts/calculate/post_run.py) | Re-run nf-co2footprint with alternative power models |
| [scripts/summarize/summaries.py](scripts/summarize/summaries.py) | Generate combined TSV summaries |
| [scripts/evaluate/accuracy_stats.py](scripts/evaluate/accuracy_stats.py) | Load and merge summaries, compute accuracy metrics |
| [scripts/visualize/paper_visualizations.py](scripts/visualize/paper_visualizations.py) | Publication-quality plots |
| [scripts/visualize/visualize.py](scripts/visualize/visualize.py) | Lower-level plotting helpers |

## Accuracy Analysis

Accuracy of estimation methods (plugin, Ichnos) is evaluated relative to RAPL as a
lower bound and the wattmeter as an upper bound.

| Metric | Formula | Interpretation |
|--------|---------|---------------|
| MPE | mean((est − ref) / ref) | Systematic bias (+ = overestimation) |
| MAPE | mean(abs((est − ref) / ref)) | Relative error magnitude |
| Std PE | std((est − ref) / ref) | Variability across repetitions |
| Within-band | RAPL ≤ est ≤ Wattmeter | Fraction of trials inside the plausible energy range |

See [scripts/evaluate/accuracy_stats.py](scripts/evaluate/accuracy_stats.py) for
`load_all_energy_data`, `trial_level_errors`, and `compute_accuracy_metrics`.

## Notebooks

- [`paper_visualizations.ipynb`](paper_visualizations.ipynb) — publication figures: energy components, model comparison, resource requirements, parallelism
- [`paper_tables.ipynb`](paper_tables.ipynb) — publication tables: main metrics, model comparison, plugin overhead, parallel runs
- [`plots_plugin_accuracy.ipynb`](plots_plugin_accuracy.ipynb) — plugin accuracy analysis: error distributions, model comparisons, resource profiles
- [`benchmark.ipynb`](benchmark.ipynb) — exploratory analysis
