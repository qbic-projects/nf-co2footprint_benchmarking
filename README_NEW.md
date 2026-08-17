# Evaluation of Energy Measurements for Nextflow Pipeline Runs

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
| Ramses | `4.1` | `standard`, `heavy`, `parallel-2`, `parallel-3`, `without-plugin` | Primary dataset: workflow accuracy, machine-specific calibration, and parallel-scaling analysis |
| Ramses | `4.3`, `4.4` | `heavy` (rnaseq) | Supplementary raw runs, not used by the paper notebooks |
| Firefly | `4.2` | `standard` | Cross-machine accuracy comparison |
| Firefly | `4.3` | `standard` | Head-node overhead analysis |

`standard` runs cover the `demo`, `detaxizer`, and `taxprofiler` pipelines;
`heavy` runs the larger `rnaseq` pipeline; `parallel-N` runs N concurrent
`taxprofiler` instances; `without-plugin` is a plugin-disabled baseline.

## Benchmarking Workflow

The full pipeline runs in four stages, each producing input for the next.

### 1. Run a benchmarking experiment

```bash
uv run python benchmark.py --experiments assets/experiments.yaml
```

`benchmark.py` connects to a remote workstation over SSH, records three
idle/background measurements (Wattmeter + RAPL), then executes each
pipeline in the experiment file the configured number of times, pulling raw
output back to `out/measurements/<machine>/<version>/<run>/`. Which stages
run per experiment is controlled by a `steps: ["run", "ichnos", "summary",
"plot"]` list in the experiment YAML — by default all four run automatically,
but each can also be run standalone via the scripts below (e.g. to re-run
only `summary` after a code fix).

### 2. Generated outputs

Each run directory ends up with:

```text
<run>/
├── background/          # idle Wattmeter + RAPL readings (flat, no subfolder)
├── pipelines/<pipeline>/
│   ├── wattmeter_*.tsv, rapl_energy_*.txt      # raw measurements
│   ├── execution_trace_*.txt                    # Nextflow trace
│   ├── co2footprint_trace_*.txt, co2footprint_data_*.yaml   # live plugin output
│   ├── ichnos_baseline/, ichnos_linear/, ichnos_minmax/      # Ichnos output (step 3)
│   └── post_run/, post_run_linear_fit/                       # post-run re-estimation (step 3)
└── summaries/            # combined TSVs (step 4)
```

### 3. Post-run and Ichnos re-estimation

Two independent tools re-derive energy estimates from the same stored
`execution_trace_*.txt`, using different CPU power models:

- **Ichnos** (`scripts/calculate/ichnos.py`) fits baseline/linear/min-max
  power models and writes `ichnos_<timestamp>-summary.txt` per model folder.
  Runs automatically as part of `benchmark.py`'s `"ichnos"` step, or standalone.
- **`post_run.py`** re-runs the plugin's own `postRun` command with an
  alternative CPU power model (TDP-per-core or a fitted linear model from
  `machine_config.json`), writing a patched `co2footprint_data_*.json` into
  `post_run/` or `post_run_linear_fit/`.

```bash
uv run python scripts/calculate/ichnos.py --measurements-dir out/measurements/ramses/4.1/standard/pipelines

uv run python scripts/calculate/post_run.py \
    -i out/measurements/ramses/4.1/standard/pipelines/taxprofiler \
    -o post_run_linear_fit -c out/measurements/ramses/machine_config.json \
    --fitted --model-key cpu_power_model_linear
```

See [scripts/calculate/run_post_run.sh](scripts/calculate/run_post_run.sh) for the
script that runs both across all machines/runs in one go.

### 4. Summary generation

```bash
uv run python -m scripts.summarize.summaries -p out/measurements/ramses/4.1/standard -m ramses
```

`scripts/summarize/summaries.py` walks every pipeline folder in a run,
matches each raw file type to its summarizer (Wattmeter, RAPL, plugin,
session, Ichnos, execution trace — including the post-run variants), and
writes one `summary_<label>_runs.tsv` per file type into `summaries/`, with
background power already subtracted for Wattmeter/RAPL. Parallel runs
(`parallel-N`) are batched by timestamp proximity into one row per batch
instead of one row per file, with numeric columns aggregated by mean
(Wattmeter/RAPL) or sum (plugin/session/Ichnos/execution trace).

### 5. Analysis

`scripts/evaluate/accuracy_stats.py` loads and merges the `summaries/*.tsv`
files across machines/versions/runs into long-format DataFrames, and computes
accuracy metrics (MPE, MAPE, within-band fraction) against RAPL/Wattmeter as
reference. `paper_tables.ipynb` and `paper_visualizations.ipynb` build on top
of this to produce the publication tables and figures.
