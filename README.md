# Evaluation of Energy Measurements on Thanos During Nextflow Pipeline Runs

This repository contains tools and notebooks to **record, summarize and evaluate
energy consumption and CO₂ emissions** for Nextflow pipelines executed on the
QBiC Thanos HPC cluster (and other servers).

---

## 🛠 Installation

Clone the repository and install the dependencies:

```bash
git clone https://github.com/qbic-projects/EnergyMeasurements.git
cd EnergyMeasurements
git submodule update --init --recursive
uv sync
```

---

## Usage

### Benchmarking
To run a benchmarking test on a remote workstation via SSH you need to follow these steps:
1. Install `sshpass`
2. Make a file `.env` at the root of the project with the following content: 
  ```
  BENCHMARKING_ADDRESS    = myserver.xyz
  BENCHMARKING_USER       = user
  BENCHMARKING_SSHPASS    = /path/to/sshpass
  ```
3. Define a `experiments` file. The structure can be inferred from [experiments.yaml](assets/experiments.yaml) or the parameter descriptions below.
4. If you want to connect to a `Voltcraft SEM6000` Wattmeter within range activate bluetooth, otherwise make sure `testing: True` is passed in the experiment definition.
5. Run your benchmarking experiment with:
  ```bash
  uv run python benchmark.py --experiments assets/experiments.yaml
  ```
  you may be prompted about your password if `BENCHMARKING_PASSWORD` was not passed as an environement parameter.

### Experiment file
Available parameters:
```yaml
- testing: <True/False>; Whether this is a test run. In a test run, it will not connect to the Bluetooth Wattmeter and will not enter `sleep 10m` during idle measurements.
- version: <version>; Version of fthe experiment
- out_dir: <out>
- server_name: <server>
- device_address: <hardware_address> of the Voltcraft SEM6000 device
- remote_nextflow_home: <dir> where the `nextflow` executable lies.
- remote_run_dir: <dir> where the run should be put on the remote machine.
- measure_background: <True/False>; Whether to measure a background before running a pipeline.
- background_name: <name> of the background
- background_cmd: <cmd>; A command that is to be executed while measuring the background.
- containerization: <engine>; A containerization engine that is to be used for pipeline runs (e.g. "singularity").

- general: 
  - *<settings>: Settings for experiments that are applied for all runs.
- runs:
  - run_name: Name of an experiment run.
    *<settings>: Settings for a run.

&<settings>
- steps: <list>; Which steps are to be completed in order. Default ["run", "ichnos", "summary", "plot"].
  - "run": Run a the pipeline
  - "ichnos": Run ichnos on pipeline results. Requires `run_dir` setting if previous step was not executed.
  - "summary": Summarize run and ichnos results. Requires `run_dir`, `server_name` and `background_name` settings if previous steps were not executed.
  - "plot": Plot the summary. Requires `summary_dir` if previous step was not executed beforehand.
- pipeline_default: <dict>; A default setting for pipelines
- pipeline_runs: <list>; A list of pipelines with their name and revision and other parameters that are not specified in `pipeline_default`
- repetitions: <number> of repetions of one pipeline
- pull_state: <str>; Whether or not to download requirements beforehand: "pull" if yes, "drop" for fresh download.
- use_plugin: <True/False>; Whether to activate the plugin or not.
- config_additions: <string>; A string that is appended to the end of the `nextflow.config` file that is used during a run.
- cores: <num>; Number of physical cores that are to be used.
- threads: <num>; Number of threads/virtual cores that are to be used. When hyperthreading is available, virtual cores are maximally distributed across the available physical cores. E.g. 16 cores, 16 threads results in 1 thread on each physical core.
- force: Whether to check for existing runs, or just run it.
```

### Config
The standard nextflow config can be found at [nextflow.config](assets/nextflow.config).

### Pipelines
The available pipelines for experiments is to be listed in [pipelines.yaml](assets/pipelines.yaml).

---

## 📂 Data Organisation

All measurement results are stored in the `out/` directory with the structure:

```text
out
├── benchmarking.log
└── measurements/
    └── <server_name>/ # e.g. ramses
        └── <version>/ # e.g 2.0
            └── <run_name>/  # e.g. standard
                ├── background/
                ├── figures/
                ├── pipelines/
                ├── <pipeline_name>/     # e.g. demo
                │   ├── ichnos_baseline/
                │   │   ├── ichnos_<timestamp>-summary.txt
                │   │   ├── ichnos_<timestamp>-trace.csv
                │   ├── ichnos_linear/
                │   ├── ichnos_minmax/
                │   ├── <pipeline_name>_<timestamp>.tsv        # Wattmeter measurements
                │   ├── execution_trace_<timestamp>.txt         # Raw Nextflow execution trace
                │   ├── co2footprint_trace_<timestamp>.tsv     # nf-co2footprint plugin output
                └── summaries/
```

**Key points**

- Folder structure follows a hierarchical approach to separate **servers**, **runs**, **pipelines**, and allow **versioning**
- **Timestamped files** – all files include a timestamp  
  `%Y-%m-%d_%H-%M-%S` to associate them with a single pipeline run.

---

## 🌱 Ichnos Output

Running the second section in `scripts/benchmarking.ipynb` produces
Ichnos output inside the corresponding pipeline folder:

- **Summary files** – `ichnos_<timestamp>-summary.txt`
- **Trace files** – `ichnos_<timestamp>-trace.csv`

Each file is grouped by the processor power model used:

- `ichnos_baseline/`
- `ichnos_linear/`
- `ichnos_minmax/`

---

## 📒 Scipts

| Script   | Purpose |
|----------|---------|
| `measure/measuring.py` | Measurning runs on a remote machine with the WattMeter. |
| `measure/Recorder.py` | Recorder interaction with the WattMeter. |
| `calculate/ichnos.py` | Calculate emissions using Ichnos based on Nextflow execution traces. |
| `summarize/summaries.py` | Generate combined `.tsv` summaries of Ichnos, nf-co2footprint and Wattmeter results. |
| `evaluate/summary_stats.ipynb` | Summarize some stats. |
| `visualize/visualize.ipynb` | Proved standardized visualization approaches. |
| `logging/logging.ipynb` | Write logs on benchmarking runs. |

---

## ✅ Summary

- Central folder: **`out/`**  
- Hierarchy: **server → version → run_name → pipelines → run**  
- Data: raw Nextflow traces, nf-co2footprint results, Wattmeter measurements, and Ichnos outputs.

Use the provided `scripts/benchmarking.ipynb` notebook to:
1. Run a pipeline remotely and measure the electricity with a Wattmeter
2. Compute emissions (Ichnos)
3. Combine and summarise measurements

Then use `scripts/visualize_results.ipynb` to:
4. Create plots and evaluate energy and CO₂ footprints.
