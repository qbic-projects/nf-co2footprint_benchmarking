# Evaluation of Energy Measurements for Nextflow Pipeline Runs

This repository contains tools and notebooks to **record, summarize, and evaluate**
energy consumption and CO2 emissions for Nextflow pipelines executed on remote
workstations, combining four measurement sources:

- **wall-plug power** from a Voltcraft SEM6000 wattmeter
- **CPU package energy** from RAPL / `perf stat`
- **task-level estimates** from the `nf-co2footprint` plugin
- **post hoc estimates** from Ichnos+ based on Nextflow execution traces

## Installation

```bash
git clone https://github.com/qbic-projects/EnergyMeasurements.git
cd EnergyMeasurements
git submodule update --init --recursive
uv sync
```

## Data

Measurements were collected on two machines and compared against two
ground-truth references — **RAPL** (CPU package energy, plus a separate DRAM
domain where exposed) and **Wattmeter** (whole-machine power draw) — while running
[nf-core](https://nf-co.re/) pipelines with the `nf-co2footprint` Nextflow
plugin enabled.

The following measurement versions are retained in
`out/measurements/<machine>/<version>/`; each has a distinct role:

| Machine | Version | Runs | Used for |
|---|---|---|---|
| Ramses | `4.1` | `standard`, `heavy`, `without-plugin` | Workflow accuracy and machine-specific calibration |
| Ramses | `4.6` | `parallel-2`, `parallel-3`, `parallel-4` | Parallel-scaling analysis |
| Ramses | `4.3`, `4.4` | `heavy` (rnaseq) | Runs used for Application Case |
| Firefly | `4.2` | `standard` | Workflow accuracy, machine-specific calibration |
| Firefly | `4.3` | `standard` | Head-node overhead analysis |
| Ramses | `4.9` | `standard`, `<pipeline>-memory-optimized`, `<pipeline>-memory-optimized-parallel-N` | Newer Nextflow/plugin versions with memory-optimized and parallel runs |
| Firefly | `4.9` | `standard` | Newer Nextflow/plugin versions on the second machine (taxprofiler, detaxizer) |

`standard` runs cover the `demo`, `detaxizer`, and `taxprofiler` pipelines;
`heavy` runs the larger `rnaseq` pipeline; `parallel-N` runs N concurrent
`taxprofiler` instances; `without-plugin` is a plugin-disabled baseline. The
parallel-scaling analysis uses `4.1`'s `standard` run as its single-instance
(N=1) baseline alongside `4.6`'s `parallel-2`/`parallel-3`/`parallel-4` runs,
since `4.6` has no `standard` run of its own. The all-runs accuracy table
(`paper_tables.ipynb`, section 1.1) and the CPU-usage-vs-error figure
(`paper_visualizations.ipynb`) combine all of the runs above except
`without-plugin`.

**`4.9` (Ramses, 14–29 Oct 2026; Firefly, 4–6 Nov 2026):** run with Nextflow
`26.10.0` and nf-co2footprint `1.4.1` on both machines. Settings per experiment:
[out/measurements/RUNS_4.9.md](out/measurements/RUNS_4.9.md).

- **Post-runs:** redone for all `4.9` runs with Nextflow `26.04.9` and plugin `1.4.1` (`post_run.py --plugin-id`); `26.10.0` fails in `postRun` with 1.4.1.
- **Idle:** `4.9` has its own idle measurements (Ramses 29 Oct, Firefly 4 Nov). Earlier idle files are in `out/archive/old/idle/`.
- `out/figures/resource_utilization/` holds per-run CPU/memory utilization
  plots, made with `scripts/evaluation/resource_stats.py`.

**Known problems in the `4.9` data** (wattmeter gaps on Firefly, two Ramses
runs with a truncated wattmeter recording, `realtime = 0` tasks in the traces,
shared meter in parallel runs, and others) are listed in
[out/measurements/KNOWN_ISSUES.md](out/measurements/KNOWN_ISSUES.md). Read it
before using these runs for energy values.

### Archive

Failed runs and replaced idle measurements are kept in [out/archive/](out/archive/README.md), outside `out/measurements/`, so that summaries and analyses skip them.

### Provenance

Each pipeline was run with its `test_full` profile. `data_provenance/` pins exactly
which upstream data snapshots those runs pulled, for reproducibility:

- `test-datasets_versions.tsv` — the `nf-core/test-datasets` git commit hash
  used per pipeline (`demo`, `detaxizer`, `taxprofiler`, `rnaseq`).
- `genome-idx-versions.json` / `ngi-igenomes-versions.json` — S3
  object-version metadata (`ETag`, size, `VersionId`, last-modified) for the
  reference genome/index files each pipeline pulled from the nf-core
  genome-idx and AWS iGenomes buckets.


## Workflow

Steps in order. Run all commands from the repo root; `<machine>` is `ramses` or
`firefly`, `<version>` e.g. `4.9`, `<run>` an experiment folder such as `standard`.

| # | Step | Command |
|---|---|---|
| 1 | Benchmark | `uv run python -m scripts.benchmark --experiments assets/<experiment>.yaml` |
| 2 | Check the data | `uv run python -m pytest scripts/evaluation/test_measurement_sanity.py -q` |
| 3 | Ichnos+ | `uv run python -m scripts.calculation.ichnos --measurements-dir out/measurements/<machine>/<version>` |
| 4 | Post-runs | `NXF_VER=26.04.9 scripts/calculation/run_post_run.sh <machine> <version> nf-co2footprint@1.4.1` |
| 5 | Summaries | `uv run python -m scripts.summarization.summarize -d out/measurements/<machine>/<version> -m <machine>` |
| 6 | Tables and figures | notebooks `notebooks/paper_tables.ipynb`, `notebooks/paper_visualizations.ipynb` |
| 7 | Check the outputs | `uv run python -m pytest` |

**1. Benchmark.** Connects to the remote workstation over SSH, records idle
(Wattmeter + RAPL), runs each pipeline of the experiment file and pulls the raw
output to `out/measurements/<machine>/<version>/<run>/`. Setup and preparation
of the machine: [Benchmarking.md](Benchmarking.md). The `steps` list in the
experiment YAML (`run`, `ichnos`, `summary`, `plot`) can already run steps 3, 5
and a summary plot automatically; each step can also be run on its own as below,
e.g. to redo only the summaries after a code fix.

**2. Check the data.** `scripts/evaluation/measurement_sanity.py` checks every
run for complete file sets, matching plugin and Nextflow traces, failed tasks,
empty cells, parsable RAPL files, matching time spans of Wattmeter, RAPL and
plugin, wattmeter gaps over 5 s, the plugin version of the post-runs, three idle
measurements per run, and equal row counts in the summaries. Set `MEASUREMENT_ROOT` to check another folder, and use `-k` to select a
run, e.g. `-k "ramses and 4.9"`. Known failures of the existing data are listed in
[out/measurements/KNOWN_ISSUES.md](out/measurements/KNOWN_ISSUES.md).

**3. Ichnos+** (`scripts/calculation/ichnos.py`) walks the folder, fits
baseline/linear/min-max power models for each `execution_trace_*.txt` and writes
`ichnos_<model>/` next to it. Options: `--model-names`, `--pipelines`, `--pue`.

**4. Post-runs** re-run the plugin's `postRun` on the stored execution traces
with an alternative CPU power model: `post_run/` (TDP per core) and
`post_run_linear_fit/` (fitted linear model), both from `machine_config.json`.
The plugin id defaults to `nf-co2footprint@1.4.0`; pass the one of the run
(`4.9`: `1.4.1`, with Nextflow `26.04.9`, see above). To refit the linear model
from the turbostress files first, see the header of
[run_post_run.sh](scripts/calculation/run_post_run.sh). For a single pipeline
folder, call `uv run python -m scripts.calculation.post_run -h`.

**5. Summaries** (`scripts/summarization/summarize.py`) walk every run folder that
has `background/` and `pipelines/`, match each raw file type to its summarizer
(Wattmeter, RAPL, plugin, session, Ichnos+, execution trace, including the
post-run variants) and write one `summary_<label>_runs.tsv` per type into
`summaries/`, with the idle power already subtracted. Parallel runs (`parallel-N`)
are batched by timestamp proximity into one row per batch (mean for
Wattmeter/RAPL, sum for the rest). Use `-p <run folder>` instead of `-d` for a
single run.

**6. Tables and figures.** `scripts/evaluation/accuracy_stats.py` merges the
`summaries/*.tsv` files across machines/versions/runs and computes accuracy
metrics (MPE, MAPE, within-band fraction) against RAPL/Wattmeter. The notebooks
build the publication tables and figures from it. Per-run CPU/memory utilization:
`uv run python -m scripts.evaluation.resource_stats -d <run folder> -f <figure.pdf>`.

**7. Check the outputs.** `pytest` (tests under `scripts/`) also checks that
tables and figures agree (`test_paper_consistency.py`) and that the summaries are
built correctly.

### Output layout

```text
<run>/
├── background/          # idle Wattmeter + RAPL readings
├── pipelines/<pipeline>/
│   ├── wattmeter_*.tsv, rapl_energy_*.txt                    # raw measurements
│   ├── execution_trace_*.txt                                  # Nextflow trace
│   ├── co2footprint_trace_*.txt, co2footprint_data_*.json     # live plugin output
│   ├── ichnos_baseline/, ichnos_linear/, ichnos_minmax/       # step 3
│   └── post_run/, post_run_linear_fit/                        # step 4
└── summaries/           # combined TSVs (step 5)
```
