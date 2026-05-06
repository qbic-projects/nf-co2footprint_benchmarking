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

Clone the repository and install dependencies:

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

   Optionally also define `BENCHMARKING_PASSWORD`.

3. Define an experiment file, for example [assets/experiments.yaml](assets/experiments.yaml).
4. Enable Bluetooth if you want to connect to a Voltcraft SEM6000 wattmeter.
   For dry runs, set `testing: True` in the experiment file.
5. Run the benchmark:

   ```bash
   uv run python benchmark.py --experiments assets/experiments.yaml
   ```

   If `BENCHMARKING_PASSWORD` is not set, you may be prompted for it.

## Experiment File

Available top-level parameters:

```yaml
- testing: <True/False>
    If True, no Bluetooth wattmeter connection is established and no real idle wait
    is performed during background measurements.

- version: <version>
- out_dir: <output directory>
- server_name: <machine label>
- device_address: <Voltcraft SEM6000 hardware address>
- remote_nextflow_home: <directory containing the nextflow executable>
- remote_run_dir: <remote run directory>
- measure_background: <True/False>
- background_name: <background label>
- background_cmd: <command executed while the background is measured>

- general:
    Settings inherited by all runs unless overridden.

- runs:
    List of concrete benchmark runs.
```

Common run-level settings:

```yaml
- run_name: <name of the benchmark run>
- steps: <list>
    Default: ["run", "ichnos", "summary", "plot"]

    - "run": execute the workflows and collect raw output
    - "ichnos": calculate Ichnos results from execution traces
    - "summary": build combined TSV summaries
    - "plot": generate standard plots from the summary folder

- pipeline_default: <dict>
- pipeline_runs: <list of pipeline definitions>
- repetitions: <number of repetitions per pipeline>
- parallel_runs: <number of parallel workflow instances>
- pull_state: "pull" | "drop" | "inspect"
- use_plugin: <True/False>
- config_additions: <string appended to nextflow.config>
- cores: <number of physical cores>
- threads: <number of logical threads>
- force: <True/False>
```

The standard Nextflow plugin / trace configuration is stored in
[assets/nextflow.config](assets/nextflow.config).

Available pipeline definitions are listed in [assets/pipelines.yaml](assets/pipelines.yaml).

## Benchmark Workflow

For each benchmark execution, the script performs the following steps:

1. connect to the remote workstation
2. connect to the SEM6000 wattmeter unless `testing: True`
3. record **three background / idle measurements**
4. execute the configured benchmark runs and pipeline repetitions
5. copy raw output files into the local `out/` directory
6. run Ichnos on the collected execution traces
7. generate combined TSV summaries

Background measurements are recorded once per benchmark execution and then copied
into each run folder.

## Output Layout

All output is written below `out/`.

```text
out/
├── benchmarking.log
├── metadata_<timestamp>.tsv
└── measurements/
    └── <machine>/
        ├── rapl/                          # machine-level background measurements
        └── <version>/
            └── <run_name>/
                ├── background/
                │   └── <background_name>/
                ├── pipelines/
                │   └── <pipeline_name>/
                └── summaries/
```

Example:

```text
out/measurements/ramses/4.1/standard/
├── background/rapl/
├── pipelines/demo/
├── pipelines/taxprofiler/
└── summaries/
```

## Generated Raw Files

### Background files

Background files represent the idle / baseline power consumption of the machine.
They are stored in:

```text
background/<background_name>/
```

Current naming:

- `wattmeter_<timestamp>.tsv`
  - SEM6000 wall-plug measurement during idle/background recording
- `rapl_<timestamp>.txt`
  - RAPL / `perf stat` output during idle/background recording

These files are used during summarization to estimate the baseline power that is
subtracted from workflow measurements.

### Pipeline files

For each workflow repetition, the pipeline folder may contain:

- `wattmeter_<pipeline>_<timestamp>.tsv`
  - raw wall-plug time series from the SEM6000
- `rapl_energy_<timestamp>.txt`
  - RAPL / `perf stat` output for the workflow run
- `execution_trace_<timestamp>.txt`
  - raw Nextflow execution trace
- `co2footprint_trace_<timestamp>.txt`
  - task-level `nf-co2footprint` output
- `co2footprint_data_<timestamp>.yaml`
  - detailed `nf-co2footprint` data file
- `co2footprint_summary_<timestamp>.txt`
  - plugin summary output if enabled
- `co2footprint_report_<timestamp>.html`
  - plugin HTML report if enabled
- `execution_timeline_<timestamp>.html`
  - Nextflow timeline
- `execution_report_<timestamp>.html`
  - Nextflow execution report
- `pipeline_dag_<timestamp>.html`
  - Nextflow DAG visualization

### Ichnos files

After the `ichnos` step, each pipeline folder may additionally contain:

- `ichnos_baseline/`
- `ichnos_linear/`
- `ichnos_minmax/`

Each of these folders typically contains:

- `ichnos_<timestamp>-summary.txt`
- `ichnos_<timestamp>-detailed-summary.txt`
- `ichnos_<timestamp>-trace.csv`

## Summary Files

Summary files are written to:

```text
summaries/
```

Typical outputs:

- `summary_wattmeter_runs.tsv`
- `summary_rapl_runs.tsv`
- `summary_plugin_runs.tsv`
- `summary_execution_trace_runs.tsv`
- `summary_ichnos_baseline_runs.tsv`
- `summary_ichnos_linear_runs.tsv`
- `summary_ichnos_minmax_runs.tsv`

Each row corresponds to **one workflow repetition** for one measurement method.

## Important Summary Columns

Not every summary file contains all columns, but these are the most important ones.

| Column | Meaning |
|---|---|
| `run` | Benchmark run name, e.g. `standard` or `without-plugin` |
| `machine` | Machine label, e.g. `ramses` or `firefly` |
| `pipeline` | Workflow name |
| `observation_method` | Measurement or estimation source |
| `timestamp` | Local Europe/Berlin timestamp associated with the run |
| `start`, `end` | Start and end of a wattmeter measurement in local time |
| `runtime[s]` | Runtime in seconds; interpretation depends on method |
| `energy_consumption[Wh]` | Energy reported for the method; for Wattmeter and RAPL this is background-subtracted, for plugin and Ichnos summaries it is the raw reported/modelled energy |
| `total_energy_consumption[Wh]` | Raw energy before baseline subtraction; for plugin and Ichnos summaries this is identical to `energy_consumption[Wh]` |
| `avg_power[W]` | Average background-subtracted power |
| `avg_total_power[W]` | Average raw power |
| `energy_consumption CPU[Wh]` | CPU energy component |
| `energy_consumption memory[Wh]` | Memory energy component |
| `CO2e[g]` | Operational CO2 emissions in grams |
| `embodied_CO2e[g]` | Embodied CO2 emissions in grams |
| `power_model` | Ichnos power model (`baseline`, `linear`, `minmax`) |
| `powerdraw_cpu[W]` | CPU power draw reported by `nf-co2footprint` |
| `read[GB]`, `write[GB]` | I/O volume extracted from execution traces |
| `cpu_usage[%]`, `cpus`, `memory[GB]`, `utilized_memory[GB]` | Execution-trace-derived resource usage summaries |

### Important interpretation details

- In `summary_wattmeter_runs.tsv`, `energy_consumption[Wh]` is the
  **background-subtracted wall-plug energy**, while `total_energy_consumption[Wh]`
  is the **raw wall-plug energy**.

- In `summary_rapl_runs.tsv`, `energy_consumption[Wh]` is the
  **background-subtracted RAPL energy**, while `total_energy_consumption[Wh]`
  is the **raw measured RAPL energy**.

- In `summary_plugin_runs.tsv`, `energy_consumption[Wh]` and
  `total_energy_consumption[Wh]` are both the **raw plugin workflow estimate**.
  No Wattmeter or RAPL idle baseline is subtracted from plugin estimates.

- In `summary_session_runs.tsv`, `energy_consumption[Wh]` is the
  **raw session total reported by `nf-co2footprint`**. No hardware background
  subtraction is applied.

- In `summary_ichnos_*_runs.tsv`, `energy_consumption[Wh]` and
  `total_energy_consumption[Wh]` are both the **raw Ichnos model output**.
  No Wattmeter or RAPL idle baseline is subtracted from Ichnos estimates.

- In `summary_plugin_runs.tsv`, `runtime[s]` is the **sum of task runtimes**
  from the plugin trace, not the wall-clock runtime of the whole workflow.

- In `summary_execution_trace_runs.tsv`, the reported runtime and resource columns
  come from the Nextflow execution trace and are not identical to wall-plug runtime.

## Regenerating Summaries

To regenerate summaries for a single benchmark run:

```bash
uv run python -m scripts.summarize.summaries \
  -p out/measurements/ramses/4.1/standard \
  -m ramses \
  -bg rapl
```

The summary script can also process a directory of runs or create a version-level
summary via its CLI options in [scripts/summarize/summaries.py](scripts/summarize/summaries.py).

## Post-Run Re-estimation

`post_run.py` re-runs the `nf-co2footprint:postRun` command on stored execution
traces and patches session-level energy values using an alternative CPU power model.
Two energy models are supported: a flat TDP-per-core value, or a linear polynomial
fitted from turbostress readings.

### Machine config files

Each machine has a config file that stores hardware specs and the fitted CPU power model:

```text
out/measurements/<machine>/machine_config.json
```

Example (`firefly`):

```json
{
    "tdp_per_core": 10.83333333,
    "logical_cores": 12,
    "memory_gb": 128,
    "cpu_power_model": "{coreUsage -> 5.056364*coreUsage + 2.724066}"
}
```

The `cpu_power_model` is a Groovy-style closure fitted by linear regression to the
turbostress readings in `dependencies/ichnos/data/ts/`. To regenerate it:

```bash
uv run python scripts/calculate/post_run.py \
    --ts_dir dependencies/ichnos/data/ts --machine firefly \
    --tdp 10.83333333 --logical_cores 12 --memory_gb 128 \
    --write-config out/measurements/firefly/machine_config.json
```

### Running post-run re-estimation

Two variants per pipeline — TDP-based and fitted linear model:

```bash
# TDP mode (uses tdp_per_core from machine_config.json)
uv run python scripts/calculate/post_run.py \
    -i out/measurements/firefly/4.1/standard/pipelines/taxprofiler \
    -o post_run \
    -c out/measurements/firefly/machine_config.json

# Fitted linear model mode
uv run python scripts/calculate/post_run.py \
    -i out/measurements/firefly/4.1/standard/pipelines/taxprofiler \
    -o post_run_linear_fit \
    -c out/measurements/firefly/machine_config.json \
    --fitted
```

A shell script that runs both variants for all machines and run directories is provided at
[scripts/calculate/run_post_run.sh](scripts/calculate/run_post_run.sh).

## Main Scripts

| Script | Purpose |
|---|---|
| [benchmark.py](benchmark.py) | Main benchmark orchestrator |
| [scripts/measure/measuring.py](scripts/measure/measuring.py) | Remote execution and measurement runner |
| [scripts/measure/Recorder.py](scripts/measure/Recorder.py) | SEM6000 recording logic |
| [scripts/calculate/ichnos.py](scripts/calculate/ichnos.py) | Run Ichnos on collected execution traces |
| [scripts/calculate/post_run.py](scripts/calculate/post_run.py) | Re-run nf-co2footprint on stored traces with alternative power models |
| [scripts/summarize/summaries.py](scripts/summarize/summaries.py) | Generate combined TSV summaries |
| [scripts/visualize/visualize.py](scripts/visualize/visualize.py) | Standard plotting helpers |

## Notebooks

Typical notebook workflow:

1. run benchmarks and collect raw output
2. generate summaries
3. inspect or compare results in notebooks such as:
   - `visualize_results.ipynb`
   - `plots_by_nadja.ipynb`

## Summary

- central output folder: `out/`
- hierarchy: `machine -> version -> run_name -> pipeline -> files`
- measurement sources: wattmeter, RAPL, `nf-co2footprint`, Ichnos
- summary tables combine raw measurements and baseline subtraction for downstream analysis
