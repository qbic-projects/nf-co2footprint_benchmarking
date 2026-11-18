# Benchmarking Experiments

How to physically run a benchmarking experiment on a workstation. For what
happens to the data afterwards (post-run, summaries, analysis), see
[README.md](README.md). The settings of the `4.9` runs are in
[out/measurements/RUNS_4.9.md](out/measurements/RUNS_4.9.md).

## Preparation

- Only the benchmarking user should be present on the platform, with no other processes running.
- Set the fan speed to 100% to avoid variations in cooling power.
- Set `kernel.perf_event_paranoid=-1` during benchmarking, so that `perf stat -e power/energy-pkg/` works.
- Set the Bluetooth address of the Voltcraft SEM6000 wattmeter as `device_address` in the experiment file. This pairs the meter. The address can differ between operating systems (e.g. a MAC address on Linux, a UUID on macOS), so check it on the machine you run on.

## Running an experiment

1. Create a `.env` file in the repo root (never commit it) with
   `BENCHMARKING_ADDRESS` and `BENCHMARKING_USER`, plus either
   `BENCHMARKING_SSH_KEY_PATH` (default, public-key login) or
   `BENCHMARKING_SSHPASS` / `BENCHMARKING_PASSWORD` (with `--password_login`,
   needs `sshpass`). Missing values are asked for interactively.
2. Define an experiment file, e.g. [assets/experiments.yaml](assets/experiments.yaml)
   (the `4.9` ones: [assets/4.9.yaml](assets/4.9.yaml), [assets/4.9-firefly.yaml](assets/4.9-firefly.yaml)).
3. Run:

   ```bash
   uv run python -m scripts.benchmark --experiments assets/experiments.yaml [--password_login] [--start_time <time>]
   ```

`scripts/benchmark.py` connects over SSH, records the idle measurements (if
`measure_background` is true, the default), then runs each pipeline the
configured number of times and pulls the raw output to
`out/measurements/<machine>/<version>/<run>/`. The `steps` list in the YAML
(`run`, `ichnos`, `summary`, `plot`) selects the stages; see the README for what
each produces.

Per pipeline run, the wattmeter (`Recorder.py`) and RAPL (`perf stat`) record
alongside the `nf-co2footprint` plugin. The config in
[assets/nextflow.config](assets/nextflow.config) enables the plugin and
Nextflow's trace, report, timeline and DAG outputs. Per-run extras (executor
limits, per-process memory, `NXF_VER`) go in `config_additions` and
`extra_variables` of the experiment file.

## Idle baseline

Before an experiment, 3 idle samples of 10 minutes are recorded (`background_cmd`,
default `perf stat … sleep 10m`, plus the wattmeter) and later subtracted from
the wattmeter and RAPL values. The `4.9` files set `measure_background: False`
because the idle measurements were taken separately and copied into each run
folder's `background/`.

## Fetching files by hand

If a run was interrupted or a file did not come through, `uv run python -m scripts.helpers.fetcher -ld <local run folder> -rd <remote dir> -ts <timestamp>` copies all remote files with that timestamp. Not tested with the current `Runner`.
