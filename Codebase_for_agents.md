# EnergyMeasurements — Agent Codebase Guide

## One-line summary

Record, summarise, and evaluate energy consumption & CO₂ emissions for Nextflow
pipeline runs on remote workstations, combining **wall-plug wattmeter**, **RAPL
/perf**, **nf-co2footprint plugin**, and **Ichnos post-hoc** estimates.

---

## Directory Layout

```
.
├── benchmark.py                  # Main orchestrator (runs experiments end-to-end)
├── benchmark.ipynb               # Notebook variant of the above
├── pyproject.toml                # Package config (uv-managed)
├── assets/
│   ├── config.yaml
│   ├── experiments.yaml          # Experiment definitions (version, runs, pipelines)
│   ├── pipelines.yaml            # Pipeline definitions (repo, revision, test-set)
│   ├── nextflow.config           # Plugin / tracing config for Nextflow
│   └── node_config_ichnos.json   # Per-machine CPU power model coefficients
├── dependencies/
│   └── ichnos/                   # Git submodule — Ichnos energy modelling
├── scripts/
│   ├── calculate/
│   │   ├── ichnos.py             # Run Ichnos on captured execution traces
│   │   └── post_run.py           # Re-estimate energy with alternative power models
│   ├── evaluate/
│   │   ├── summary_stats.py      # Basic pairwise %-difference stats (older)
│   │   └── accuracy_stats.py     # Main accuracy analysis (MPE, MAPE, within-band)
│   ├── helpers/helper.py         # Misc shared helpers
│   ├── logging/
│   │   ├── logging.py            # Logging setup
│   │   └── metadata.py           # Metadata recording
│   ├── measure/
│   │   ├── measuring.py          # SSH remote execution, BLE/wattmeter/perf recording
│   │   ├── Recorder.py           # SEM6000 BLE wattmeter recorder
│   │   └── measure_PkgWatt.sh    # Shell wrapper for turbostat
│   ├── summarize/
│   │   ├── summaries.py          # **Core** — generates all combined TSV summaries
│   │   └── test_summaries.py     # Unit tests for summarizers
│   └── visualize/
│       ├── visualize.py          # Standard plotting (bar charts, radar, etc.)
│       └── accuracy_plots.py     # Accuracy-specific plots (faceted energy, % errors)
├── out/
│   ├── measurements/
│   │   ├── <machine>/
│   │   │   ├── machine_config.json
│   │   │   └── <version>/ (e.g. "4.1")
│   │   │       ├── <run>/ (e.g. "standard", "parallel-3")
│   │   │       │   ├── background/<bg_name>/
│   │   │       │   ├── pipelines/<pipeline>/
│   │   │       │   └── summaries/
│   │   │       │       ├── summary_wattmeter_runs.tsv
│   │   │       │       ├── summary_rapl_runs.tsv
│   │   │       │       ├── summary_plugin_runs.tsv
│   │   │       │       ├── summary_session_runs.tsv
│   │   │       │       ├── summary_execution_trace_runs.tsv
│   │   │       │       └── summary_ichnos_{baseline,linear,minmax}_runs.tsv
│   │   │       └── version_summary.tsv   # Combined across runs (optional)
│   └── plots/                    # Generated figures
├── visualize_results.ipynb
└── plots_by_nadja.ipynb
```

### Hierarchy

```
machine → version → run → pipeline → measurement files
```

---

## Data Flow

```
1. RECORD ─── benchmark.py → measuring.py
   ├── Wattmeter (SEM6000 BLE)  → wattmeter_<ts>.tsv
   ├── perf stat (RAPL)         → rapl_energy_<ts>.txt
   ├── nf-co2footprint plugin   → co2footprint_trace_<ts>.txt
   │                              co2footprint_data_<ts>.yaml
   └── Nextflow execution trace → execution_trace_<ts>.txt

2. ESTIMATE ─── ichnos.py
   └── ichnos_{baseline,linear,minmax}/ichnos_<ts>-summary.txt

3. SUMMARISE ─── summaries.py
   └── summaries/<run>/summary_{wattmeter,rapl,plugin,ichnos_*}_runs.tsv

4. ANALYSE ─── accuracy_stats.py + accuracy_plots.py
   ├── load_and_merge_summaries() → wide DataFrame (1 row / trial)
   ├── trial_level_errors()       → long DataFrame (PE per method × reference)
   ├── compute_accuracy_metrics() → summary table (MPE, MAPE, etc.)
   ├── plot_faceted_energy()      → bar chart (run × pipeline × method)
   └── plot_percentage_errors()   → dot plot (pipeline-coloured % errors)
```

---

## Key Files — Detail

### `scripts/summarize/summaries.py` (1142 lines)

**Per-file summarizers** (one row out per file in):

| Function | Input | Key columns |
|----------|-------|-------------|
| `summarize_wattmeter` | `wattmeter_*.tsv` | `energy_consumption[Wh]` (background-subtracted), `total_energy_consumption[Wh]` (raw), `avg_power[W]`, `avg_current[A]`, `avg_voltage[V]` |
| `summarize_rapl` | `rapl_energy_*.txt` | `energy_consumption[Wh]` (subtracted), `total_energy_consumption[Wh]` (raw), `avg_power[W]` |
| `summarize_co2trace` | `co2footprint_trace_*.txt` | `energy_consumption[Wh]` = CPU + memory, `energy_consumption CPU[Wh]`, `energy_consumption memory[Wh]`, `CO2e[g]` |
| `summarize_co2session` | `co2footprint_data_*.yaml` | Per-task breakdown + session totals |
| `summarize_ichnos` | `ichnos_*-summary.txt` | `energy_consumption[Wh]`, `energy_consumption CPU[Wh]`, `energy_consumption memory[Wh]`, `CO2e[g]`, `embodied_CO2e[g]` |
| `summarize_execution_trace` | `execution_trace_*.txt` | `runtime[s]`, `duration[s]`, `read[GB]`, `write[GB]`, `cpu_usage[%]`, `cpus`, `memory[GB]` |

**Aggregation layer**:

| Function | Purpose |
|----------|---------|
| `summarize_run_summary_tables(run_path, machine, background, ichnos_models, ignored)` | Processes one run directory → all summary TSVs |
| `summarize_folder(dir_path, machine, ...)` | Walks a version directory, calls above for every subdir with `background/` + `pipelines/` |
| `summarize_version(version_path)` | Concatenates all summar* TSVs into `version_summary.tsv` |

**Parallel run handling** (added for v4.1+):

- Detected via `"parallel" in run_name.lower()`
- Files grouped into **batches** by timestamp proximity (gap ≤ 1 s → same batch)
- Aggregation per batch:
  - `wattmeter`, `rapl` → **mean** of numeric columns
  - `plugin`, `session`, `execution_trace`, `ichnos_*` → **sum** of numeric columns
  - `runtime[s]` → **max** always (never mean/sum)
- `check_num_runs` assertion skipped (warning logged instead)

**CLI**:
```bash
# Single run
uv run python -m scripts.summarize.summaries -p <run_path> -m <machine> -bg rapl

# All runs in a version directory
uv run python -m scripts.summarize.summaries -d <version_path> -m <machine> -bg rapl

# Version-level summary (combine all run summaries)
uv run python -m scripts.summarize.summaries -d <version_path> -v
```

### `scripts/evaluate/accuracy_stats.py` (185 lines)

| Function | Returns | Key columns |
|----------|---------|-------------|
| `load_and_merge_summaries(version_path, runs, exclude_pipelines=["demo"], run_rename_map=None)` | Wide DataFrame | `run`, `pipeline`, `trial_index`, `Wattmeter[Wh]`, `RAPL[Wh]`, `Plugin[Wh]`, `Ichnos[Wh]` |
| `trial_level_errors(merged)` | Long DataFrame | `run`, `pipeline`, `method`, `reference` (RAPL/Wattmeter/within_band), `pe`, `ape` |
| `compute_accuracy_metrics(error_df)` | Summary DataFrame | `MPE_RAPL[%]`, `MAPE_RAPL[%]`, `std_PE_RAPL[%]`, `MPE_WM[%]`, `MAPE_WM[%]`, `std_PE_WM[%]`, `within_band_fraction` |

**`run_rename_map`** allows renaming runs without touching directories:
```python
df = load_and_merge_summaries("out/.../4.1", ["standard", "parallel"],
                              run_rename_map={"parallel": "parallel-3"})
```

### `scripts/visualize/accuracy_plots.py` (235 lines)

| Function | Returns | What it shows |
|----------|---------|---------------|
| `plot_faceted_energy(merged, run_order, save, save_dir)` | `plt.Figure` | Row-faceted bar chart: run × pipeline, hue = method, with strippoints |
| `plot_percentage_errors(error_df, run_order, pipeline_palette, save, save_dir)` | `plt.Figure` | Dot plot: pipeline-coloured trials + reference-coloured mean±SD per method |

### `assets/experiments.yaml` — Experiment config schema

```yaml
version: "4.1"
out_dir: "/path/to/out"
server_name: "ramses"
device_address: "<BLE address>"

general:
  pipeline_default: {repo: "nf-core", test_set: "test_full", containerization: "apptainer"}
  pipeline_runs: [{"name": "demo", "revision": "1.1.0"}, ...]
  steps: ["run", "ichnos", "summary"]
  pull_state: "pull"
  repetitions: 3
  rapl_cmd: "perf stat -e power/energy-pkg/"

runs:
  - run_name: "standard"
    repetitions: 2
    pipeline_runs: [{"name": "detaxizer", "revision": "1.3.0"}]
  - run_name: "parallel-3"
    parallel_runs: 3          # ← runs N concurrent instances
```

---

## Summary Table Schemas

### `summary_wattmeter_runs.tsv`

| Column | Type | Meaning |
|--------|------|---------|
| `observation_method` | str | "Watt-Meter" |
| `run` | str | Run name |
| `machine` | str | Machine label |
| `pipeline` | str | Pipeline name |
| `timestamp` | datetime | Local Europe/Berlin |
| `runtime[s]` | float | Wall-clock runtime |
| `energy_consumption[Wh]` | float | **Background-subtracted** wall-plug energy |
| `total_energy_consumption[Wh]` | float | Raw wall-plug energy |
| `avg_power[W]` | float | Background-subtracted avg power |
| `avg_total_power[W]` | float | Raw avg power |
| `start`, `end` | datetime | Measurement window |

### `summary_rapl_runs.tsv`

| Column | Meaning |
|--------|---------|
| `observation_method` | "RAPL (perf stats)" |
| `energy_consumption[Wh]` | Background-subtracted RAPL CPU energy |
| `total_energy_consumption[Wh]` | Raw RAPL energy |
| `avg_power[W]` | Average CPU power |
| `runtime[s]` | Measurement duration |

### `summary_plugin_runs.tsv`

| Column | Meaning |
|--------|---------|
| `observation_method` | "nf-co2footprint (linear TDP)" |
| `energy_consumption CPU[Wh]` | CPU energy estimate |
| `energy_consumption memory[Wh]` | Memory energy estimate |
| `energy_consumption[Wh]` | Total = CPU + memory (no background sub.) |
| `runtime[s]` | **Sum of task runtimes**, not wall-clock |
| `powerdraw_cpu[W]` | Constant per-machine TDP value |
| `CO2e[g]` | Operational emissions |

### `summary_ichnos_*_runs.tsv`

| Column | Meaning |
|--------|---------|
| `observation_method` | "Ichnos (linear fit)" / "Ichnos (baseline)" / "Ichnos (minmax)" |
| `power_model` | ichnos model name |
| `energy_consumption CPU[Wh]` | CPU energy from model |
| `energy_consumption memory[Wh]` | Memory energy from model |
| `energy_consumption[Wh]` | Total |
| `embodied_CO2e[g]` | Embodied emissions (typically 0) |

---

## Accuracy Analysis Workflow

### Console / notebook
```python
from scripts.evaluate.accuracy_stats import (
    load_and_merge_summaries, trial_level_errors, compute_accuracy_metrics,
)
from scripts.visualize.accuracy_plots import (
    plot_faceted_energy, plot_percentage_errors,
)

df = load_and_merge_summaries(
    "out/measurements/ramses/4.1",
    ["standard", "parallel", "parallel-2", "heavy"],
    run_rename_map={"parallel": "parallel-3"},
)

errors = trial_level_errors(df)
metrics = compute_accuracy_metrics(errors)

plot_faceted_energy(df).show()
plot_percentage_errors(errors).show()
```

### Interpretation conventions

- **Wattmeter** = upper bound (total wall-plug)
- **RAPL/perf** = lower bound (at minimum CPU package)
- **Truth band** = [RAPL, Wattmeter]
- **Plugin / Ichnos estimates** ideally lie within this band
- MPE < 0 → underestimation; MPE > 0 → overestimation
- `within_band_fraction` = 1.0 means all trials fall inside the band

---

## Common CLI Commands

```bash
# Generate summaries
uv run python -m scripts.summarize.summaries -p out/.../standard -m ramses -bg rapl
uv run python -m scripts.summarize.summaries -d out/.../4.1 -m ramses -bg rapl

# Version-level summary
uv run python -m scripts.summarize.summaries -d out/.../4.1 -v

# Run accuracy metrics + plots
uv run python -c "
from scripts.evaluate.accuracy_stats import load_and_merge_summaries, trial_level_errors, compute_accuracy_metrics
df = load_and_merge_summaries('out/measurements/ramses/4.1',
    ['standard', 'parallel', 'parallel-2', 'heavy'],
    run_rename_map={'parallel': 'parallel-3'})
print(compute_accuracy_metrics(trial_level_errors(df)).to_string(index=False))
"
```

---

## Important Conventions

1. **Background subtraction**: Wattmeter and RAPL summaries have `energy_consumption[Wh]` (subtracted) and `total_energy_consumption[Wh]` (raw). Plugin / Ichnos summaries have both columns identical (no subtraction).

2. **n_trials** in metrics tables = number of batches for parallel runs (not number of files). E.g. parallel-3 taxprofiler: 3 batches = 3 trials, not 9 files.

3. **`runtime[s]`** always uses max across batch instances, never sum or mean.

4. **`run_rename_map`** transforms run labels after loading — use to align directory names with display names without renaming directories.

5. **`demo`** pipeline is typically excluded from analysis (short showcase run with ~30s duration that skews results).

6. **Machines**: `ramses` (AMD EPYC 64-core), `firefly` (Intel Xeon 12-core). Each has a `machine_config.json` with TDP and power model.

7. All measurements run via SSH on remote workstations; local machine only orchestrates and stores results.

8. Package managed with `uv` — always use `uv run python ...` or `uv run python -m ...`.
