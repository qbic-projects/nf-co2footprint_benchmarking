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

**`4.9` (Ramses, 14–19 Oct 2026):** run with Nextflow `26.10.0` and
nf-co2footprint `1.4.1` (all earlier versions used `1.2.1` or `1.4.0`), on
taxprofiler `2.0.1`, detaxizer `1.3.0` and rnaseq `3.23.0`; experiment
definition in `assets/4.9.yaml`. `standard` holds 6 taxprofiler replicates and
one detaxizer and one rnaseq run. The `*-memory-optimized` runs set a reduced
memory request per process (whole GB, in the format of the HTML report's
memory recommendation) and limit the executor to 64 CPUs / 125 GB;
`*-memory-optimized-parallel-N` run N such instances concurrently. Like `4.3`, `4.4` and `4.6`, `4.9` reuses the idle
(background) measurements from 5 June 2026. The completed runs are
`standard`, `taxprofiler-memory-optimized` (+ `parallel-2/3/4`) and
`rnaseq-memory-optimized` (+ `parallel-2`). `out/figures/resource_utilization/`
holds per-run CPU/memory utilization plots, made with
`scripts/evaluation/resource_stats.py`.

### Failed runs (`out/bak/`)

Failed or incomplete runs are kept in `out/bak/<machine>/<version>/`, outside
`out/measurements/`, so that summaries and analyses skip them:

| Location | Content |
|---|---|
| `out/bak/ramses/4.6/parallel-3`, `parallel-4` | Erroneous instances of the `4.6` parallel runs (29 Aug 2026), moved out of `out/measurements/ramses/4.6/` on 1 Sep 2026 |
| `out/bak/ramses/4.9/rnaseq-memory-optimized-parallel-3`, `-parallel-4` | Incomplete: fewer execution traces than Wattmeter files (2 of 3, 1 of 8), failed `STAR_ALIGN_IGENOMES` tasks |
| `out/bak/ramses/4.9/detaxizer-memory-optimized` (+ `-parallel-2`) | Failed: only Wattmeter files (a single reading for the single run), no traces or plugin output |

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
