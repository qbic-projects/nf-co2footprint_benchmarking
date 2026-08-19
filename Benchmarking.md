# Benchmarking Experiments

How to physically run a benchmarking experiment on a workstation. For what
happens to the data afterwards (post-run re-estimation, summaries, analysis),
see [README.md](README.md).

## Preparation

- Only the benchmarking user should be present on the platform.
- The workstation must be emptied of other processes.
- The fan speed should be set to 100% to avoid variations in cooling power.
- `kernel.perf_event_paranoid=-1` needs to be set during benchmarking for
  `perf stat -e power/energy-pkg/` to work.

## Running an experiment

Requires SSH access to the target machine and a connected SEM6000 wattmeter
(paired over Bluetooth), plus a `.env` file in the repo root with
`BENCHMARKING_ADDRESS`/`BENCHMARKING_USER`/`BENCHMARKING_SSHPASS` (or
`BENCHMARKING_PASSWORD`).

1. Install `sshpass` if you do not want to use `--auto_login`.
2. Define an experiment file, for example
   [assets/experiments.yaml](assets/experiments.yaml).
3. Run:

   ```bash
   uv run python -m scripts.benchmark --experiments assets/experiments.yaml
   ```

`scripts/benchmark.py` connects to the workstation over SSH, records idle/
background measurements (see below), then executes each pipeline in the
experiment file the configured number of times, pulling raw output back to
`out/measurements/<machine>/<version>/<run>/`. Which stages run is controlled
by a `steps: ["run", "ichnos", "summary", "plot"]` list in the experiment
YAML — see [README.md](README.md) for what each stage produces.

## Config

Pipelines run with the plugin/trace config in
[assets/nextflow.config](assets/nextflow.config), which enables the
`nf-co2footprint` plugin (live trace + provenance JSON), Nextflow's own
timeline/report/DAG/execution-trace outputs, and a `resourceLimits` cap.

## Measuring

Two measurements run per pipeline execution: the `nf-co2footprint` plugin
(via the Nextflow config above) and wall-plug power from the SEM6000
wattmeter (via Bluetooth). Both are started/stopped automatically by
`scripts/benchmark.py` — no manual steps needed beyond the preparation above.

### Idle baseline

Before each experiment, 3 idle/background samples are recorded (10 minutes
each, with the workstation otherwise untouched) to establish the baseline
power draw later subtracted from each measurement. See README.md's
"4. Summary generation" section for how this baseline is used.
