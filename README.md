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

`standard` runs cover the `demo`, `detaxizer`, and `taxprofiler` pipelines;
`heavy` runs the larger `rnaseq` pipeline; `parallel-N` runs N concurrent
`taxprofiler` instances; `without-plugin` is a plugin-disabled baseline. The
parallel-scaling analysis uses `4.1`'s `standard` run as its single-instance
(N=1) baseline alongside `4.6`'s `parallel-2`/`parallel-3`/`parallel-4` runs,
since `4.6` has no `standard` run of its own. The all-runs accuracy table
(`paper_tables.ipynb`, section 1.1) and the CPU-usage-vs-error figure
(`paper_visualizations.ipynb`) combine all of the runs above except
`without-plugin`.

**Known gap in `4.6`:** one `parallel-4` replicate
(`execution_trace_2026-09-03_01-03-12.txt`, in
`out/measurements/ramses/4.6/parallel-4/pipelines/taxprofiler/`) has no
matching `co2footprint_data_2026-09-03_01-03-12.{yaml,json}` — that run's
live plugin provenance write never completed, so `summary_session_runs.tsv`
for that run has one fewer row than the other summary files. Unrelated: a
different `parallel-4` replicate had one task OOM-killed and automatically
retried by Nextflow (`status=FAILED`, exit 137); the retry completed
normally, but the failed attempt's wasted runtime/CPU/memory is excluded
from `summary_execution_trace_runs.tsv` (see `summarize_execution_trace` /
`load_raw_execution_traces`, which both drop `FAILED` rows).

### Provenance

Each pipeline was run with its `test_full` profile. `data_provenance/` pins exactly
which upstream data snapshots those runs pulled, for reproducibility:

- `test-datasets_versions.tsv` — the `nf-core/test-datasets` git commit hash
  used per pipeline (`demo`, `detaxizer`, `taxprofiler`, `rnaseq`).
- `genome-idx-versions.json` / `ngi-igenomes-versions.json` — S3
  object-version metadata (`ETag`, size, `VersionId`, last-modified) for the
  reference genome/index files each pipeline pulled from the nf-core
  genome-idx and AWS iGenomes buckets.


## Benchmarking Workflow

### 1. Run a benchmarking experiment

`scripts/benchmark.py` connects to a remote workstation over SSH, records
idle/background measurements (Wattmeter + RAPL), then executes each pipeline
in the experiment file the configured number of times, pulling raw output
back to `out/measurements/<machine>/<version>/<run>/`. See
[Benchmarking.md](Benchmarking.md) for how to physically run one — reviewers
reproducing only the analysis below can skip that and start from the
retained data in `out/measurements/`.

Which stages run per experiment is controlled by a `steps: ["run", "ichnos",
"summary", "plot"]` list in the experiment YAML — by default all four run
automatically, but each can also be run standalone via the scripts below
(e.g. to re-run only `summary` after a code fix).

### 2. Generated outputs

Each run directory ends up with:

```text
<run>/
├── background/          # idle Wattmeter + RAPL readings 
├── pipelines/<pipeline>/
│   ├── wattmeter_*.tsv, rapl_energy_*.txt      # raw measurements
│   ├── execution_trace_*.txt                    # Nextflow trace
│   ├── co2footprint_trace_*.txt, co2footprint_data_*.yaml   # live plugin output
│   ├── ichnos_baseline/, ichnos_linear/, ichnos_minmax/      # Ichnos+ output (step 3)
│   └── post_run/, post_run_linear_fit/                       # post-run re-estimation (step 3)
└── summaries/            # combined TSVs (step 4)
```

### 3. Post-run and Ichnos+ re-estimation

Two independent tools re-derive energy estimates from the same stored
`execution_trace_*.txt`, using different CPU power models:

- **Ichnos+** (`scripts/calculation/ichnos.py`) fits baseline/linear/min-max
  power models and writes `ichnos_<timestamp>-summary.txt` per model folder.
  Runs automatically as part of `scripts/benchmark.py`'s `"ichnos"` step, or standalone.
- **`post_run.py`** re-runs the plugin's own `postRun` command with an
  alternative CPU power model (TDP-per-core or a fitted linear model from
  `machine_config.json`), writing a patched `co2footprint_data_*.json` into
  `post_run/` or `post_run_linear_fit/`.

```bash
uv run python scripts/calculation/ichnos.py --measurements-dir out/measurements/ramses/4.1/standard/pipelines

uv run python scripts/calculation/post_run.py \
    -i out/measurements/ramses/4.1/standard/pipelines/taxprofiler \
    -o post_run_linear_fit -c out/measurements/ramses/machine_config.json \
    --fitted --model-key cpu_power_model_linear
```

See [scripts/calculation/run_post_run.sh](scripts/calculation/run_post_run.sh) for the
script that runs both across all machines/runs in one go.

### 4. Summary generation

```bash
uv run python -m scripts.summarization.summarize -p out/measurements/ramses/4.1/standard -m ramses
```

`scripts/summarization/summarize.py` walks every pipeline folder in a run,
matches each raw file type to its summarizer (Wattmeter, RAPL, plugin,
session, Ichnos+, execution trace — including the post-run variants), and
writes one `summary_<label>_runs.tsv` per file type into `summaries/`, with
background power already subtracted for Wattmeter/RAPL. Parallel runs
(`parallel-N`) are batched by timestamp proximity into one row per batch
instead of one row per file, with numeric columns aggregated by mean
(Wattmeter/RAPL) or sum (plugin/session/Ichnos+/execution trace).

### 5. Analysis

`scripts/evaluation/accuracy_stats.py` loads and merges the `summaries/*.tsv`
files across machines/versions/runs into long-format DataFrames, and computes
accuracy metrics (MPE, MAPE, within-band fraction) against RAPL/Wattmeter as
reference. `notebooks/paper_tables.ipynb` and `notebooks/paper_visualizations.ipynb` build on top
of this to produce the publication tables and figures.
