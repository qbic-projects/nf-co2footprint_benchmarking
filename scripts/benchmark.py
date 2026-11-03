"""
Benchmarking script for nf-co2footprint.

Execution (must be run as a module — a direct `python scripts/benchmark.py`
invocation puts scripts/ on sys.path ahead of the stdlib, so scripts/logging/
shadows the standard library's own logging module):
```bash
uv run python -m scripts.benchmark --experiments assets/experiments.yaml
```
"""

import argparse
import asyncio
import getpass
import os
import re
import shutil
import subprocess
import time
import traceback
from datetime import datetime, timedelta
from os.path import abspath, join

from tqdm.auto import tqdm

from scripts.calculation.ichnos import Runner as Ichnos_Runner
from scripts.evaluation.measurement_sanity import sanity_report
from scripts.helpers.helper import (
    format_dict,
    merge_on_subset,
    put_if_absent,
    read_env,
    read_yaml,
)
from scripts.logging.logging import logger
from scripts.measurement.measuring import Runner as Measurement_Runner
from scripts.measurement.measuring import (
    modify_plugin_usage,
    modify_threads,
    test_connection,
)
from scripts.measurement.Recorder import Recorder
from scripts.summarization.summarize import summarize_run_summary_tables
from scripts.visualization.visualize import plot_summary_box_arrows

# ARGUMENTS
parser = argparse.ArgumentParser("nf-co2footprint benchmark")
parser.add_argument("--experiments")
parser.add_argument("--start_time")
parser.add_argument(
    "--password_login",
    action="store_true",
    help="Whether to use sshpass with a password for access to the server. If not set, another login method (pubkey) without password is assumed.",
)


# Helpers
async def hello_connect(ssh_pass: list[str], user: str, address: str):
    """
    Test the connection to the remote with sshpass.
    """
    process = await test_connection(ssh_pass, user, address)
    stdout, _stderr = await process.communicate()
    assert stdout == b"Hello there!\n", (
        f"No connection to the server '{user}@{address}' could be established."
    )
    logger.log(stdout.decode().strip(), level="DEBUG", verbosity=0)


async def measure_background(
    machine_pipeline_runner,
    machine_out_dir: str,
    background_name: str = "idle",
    background_cmd: str | None = None,
    testing: bool | None = None,
):
    """
    Measure the background power consumption of a machine, when a single or no command is run.
    """
    background_files = []
    for i in tqdm(range(3), "Measuring background"):
        outfile = None
        cmd = None
        timestamp = None
        if background_cmd:
            timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            cmd = background_cmd.replace("<background_file>", f"rapl_{timestamp}")
            outfile = next(arg for arg in cmd.split() if timestamp in arg)

        export_path = await machine_pipeline_runner.measure_over_time(
            machine_out_dir,
            "10m",
            background_name,
            cmd,
            timestamp,
            file_prefix="wattmeter",
        )

        if not testing:
            background_files.append(export_path)
            # Sleep 10 min to give the workstation time to settle into background
            await asyncio.sleep(10 * 60)

        if outfile:
            machine_pipeline_runner.fetch_remote_files(
                join(machine_out_dir, background_name), [outfile]
            )
            machine_pipeline_runner.clean_remote_files(outfile)
            background_files.append(join(machine_out_dir, background_name, outfile))
    return background_files


async def run_benchmark(
    run_name: str,
    run_version: str,
    machine_pipeline_runner,
    machine_out_dir: str,
    remote_run_dir: str,
    remote_nextflow_home: str,
    pipeline_runs: list[dict],
    pipeline_default: dict | None = None,
    repetitions: int = 10,
    parallel_runs: int = 1,
    clean_start: bool = True,
    pull_state: str = "pull",
    cores: int = 0,
    threads: int = 0,
    use_plugin: bool = True,
    config_path: str = join(os.path.abspath("."), "assets", "nextflow.config"),
    turbostat_path: str = join(
        os.path.abspath("."), "scripts", "measurement", "measure_PkgWatt.sh"
    ),
    rapl_measurements: bool = True,
    extra_variables: dict[str, str] | None = None,
    config_additions: str = "",
    rapl_cmd: str = "perf stat -e power/energy-pkg/,power/energy-cores/,power/energy-ram/",
    retries: int = 0,
    force: bool = False,
    experimental: bool = False,
) -> tuple[str, list[str]]:
    """
    Run a benchmarking experiment.
    """
    if pipeline_default is None:
        pipeline_default = {}
    if extra_variables is None:
        extra_variables = {}

    # Supply config
    with open(config_path, "r") as config_file:
        config = config_file.read()
        config = modify_threads(config, threads)
        config = modify_plugin_usage(config, use_plugin)
        config += config_additions

    with open(turbostat_path, "r") as turbostat_file:
        turbostat = turbostat_file.read()

    export_paths = []
    run_out_dir = join(machine_out_dir, run_version, run_name)
    scheduled_repetitions = repetitions
    for pipeline_run in pipeline_runs:
        # Incorporate defaults into run
        pipeline_run = pipeline_default | pipeline_run

        pipeline_out = join(run_out_dir, "pipelines", pipeline_run["name"])

        # Determine previous repetitions and remaining runs
        repetitions = scheduled_repetitions
        if not force:
            prev_repetitions = 0
            if os.path.isdir(pipeline_out):
                prev_repetitions = round( len([entry for entry in os.listdir(pipeline_out) if entry.endswith(".log")]) / parallel_runs )
                repetitions = repetitions - prev_repetitions

            # Logging execution schedule
            logger.log(
                f"Pipeline run with path {pipeline_out} has {prev_repetitions}/{scheduled_repetitions} repetitions of {parallel_runs} parallel runs."
            )
            if repetitions < 1:
                logger.log(
                    "No remaining executions. Move directory, delete runs, or change number of scheduled repetitions to rerun experiment."
                )
                continue
            else:
                logger.log(
                    f"Executing remaining {repetitions} runs."
                )

        # Do run and fetch results
        failed_repetitions = 0
        all_exceptions = []
        for i in tqdm(range(repetitions), "Recording runs"):
            timestamp = datetime.now()
            timestamps = [
                (timestamp + timedelta(seconds=i)).strftime("%Y-%m-%d_%H-%M-%S")
                for i in range(parallel_runs)
            ]
            try:
                (
                    export_path,
                    fetch_globs,
                    exceptions
                ) = await machine_pipeline_runner.measure_pipeline(
                    pipeline_run,
                    remote_run_dir,
                    remote_nextflow_home,
                    run_out_dir,
                    config,
                    turbostat,
                    clean_start,
                    pull_state,
                    cores,
                    threads,
                    rapl_cmd if rapl_measurements else None,
                    retries,
                    timestamps,
                    experimental,
                    extra_variables,
                )
                export_paths.append(export_path)
                machine_pipeline_runner.fetch_remote_files(
                    join(run_out_dir, "pipelines", pipeline_run["name"]), fetch_globs
                )
                all_exceptions += exceptions
            except Exception as e:
                failed_repetitions += 1
                logger.log(str(e), level="ERROR", verbosity=2)
                continue
            if exceptions:
                failed_repetitions += 1
        if failed_repetitions > 0:
            logger.log(
                f"There were {failed_repetitions} failed repetitions of {pipeline_run}.\n" +
                f"The following errors were reported: {'\n'.join([str(e) for e in all_exceptions])}"
            )

    return run_out_dir, export_paths


def get_env_var(name: str, env: dict):
    return os.environ.get(name) or env.get(name)


def wait_until(start_time_str: str):
    if start_time_str:
        now = datetime.now()
        start_time = datetime.fromisoformat(start_time_str).replace(tzinfo=None)
        if start_time.timestamp() > now.timestamp():
            difference = start_time - now
            time.sleep(difference.total_seconds())


async def main(experiments_path: str, start_time_str: str, password_login: bool):
    step = "setup"
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    try:
        # Determine environment parameters
        base_dir = abspath(".")

        env = read_env()
        address = get_env_var("BENCHMARKING_ADDRESS", env) or input("Address:")
        user = get_env_var("BENCHMARKING_USER", env) or input("Username:")
        if password_login:
            password = get_env_var("BENCHMARKING_PASSWORD", env) or getpass.getpass()
            ssh_pass_path = (
                get_env_var("BENCHMARKING_SSHPASS", env)
                or subprocess.check_output(["which", "sshpass"]).strip().decode()
            )
            ssh_pass_cmd = [ssh_pass_path, "-p", password]
            ssh_key_path = None
        else:
            ssh_key_path = get_env_var("BENCHMARKING_SSH_KEY_PATH", env) or input("SSH key_id:")
            password = None
            ssh_pass_cmd = []

        # Wait until set timestamp
        wait_until(start_time_str)

        # Define experiment options
        experiment_config = read_yaml(experiments_path)
        experiment_options = format_dict(
            experiment_config,
            {"address": address, "user": user, "password": password},
        )
        experiment_options = put_if_absent(
            experiment_options,
            "measurement_out_dir",
            join(experiment_options["out_dir"], "measurements"),
        )
        experiment_options = put_if_absent(
            experiment_options,
            "machine_out_dir",
            join(
                experiment_options["measurement_out_dir"],
                experiment_options["server_name"],
            ),
        )

        logger.set_path(join(experiment_options["out_dir"], "benchmarking.log"))
        logger.log("Defined environment.", step=True)
        logger.log(
            f"Experiment options: {experiment_options}",
            step=False,
            level="DEBUG",
            verbosity=0,
        )

        # Test connection
        await hello_connect(ssh_pass_cmd, user, address)

        logger.log("Tested SSH connection.", step=True)

        # Prepare recording
        recorder = Recorder(
            device_name="SEM6000",
            device_address=experiment_options.get("device_address"),
            testing=experiment_options.get("testing"),
        )
        await recorder.connect_to_meter()

        logger.log("Connected to Bluetooth Watt Recorder.", step=True)
        logger.log(
            f"Recorder name: {recorder.device_name}, address: {recorder.device_address}",
            step=False,
            level="DEBUG",
            verbosity=0,
        )

        machine_pipeline_runner = Measurement_Runner(
            recorder, user, address, password, ssh_key_path, ssh_pass_cmd
        )

        logger.log("Defined pipeline runner.", step=True)

        logger.log("Read pipelines.", step=True)

        # EXPERIMENT 0: Measure Idle
        step = "background"
        background_dir = join(
            experiment_options["machine_out_dir"],
            experiment_options.get("background_name", "idle"),
        )
        background_files = None
        if experiment_options.get("measure_background", True):
            background_files = await measure_background(
                machine_pipeline_runner=machine_pipeline_runner,
                machine_out_dir=experiment_options["machine_out_dir"],
                background_name=experiment_options.get("background_name", "idle"),
                background_cmd=experiment_options.get("background_cmd"),
                testing=experiment_options.get("testing"),
            )

        logger.log("Measured background.", step=True)
        logger.log(
            f"Background files: {background_files}",
            step=False,
            level="DEBUG",
            verbosity=0,
        )

        # EXPERIMENTS 1-X: Run multiple pipelines
        for run_options in tqdm(experiment_options["runs"], "Completed runs"):
            try:
                # Fill child with parent options, if missing
                run_options = put_if_absent(
                    run_options, "run_name", experiment_options.get("name")
                )
                run_options = put_if_absent(
                    run_options, "run_version", experiment_options["version"]
                )
                run_options = merge_on_subset(
                    run_options,
                    experiment_options,
                    ["machine_out_dir", "remote_run_dir", "remote_nextflow_home"],
                )
                logger.log(
                    f"🎬 Starting run: \033[1m{run_options.get('run_name')}\033[0m",
                    step=True,
                    level="INFO",
                    verbosity=1,
                )

                # Add general options
                run_options = experiment_options["general"] | run_options

                logger.log("Defined run options.", step=True)
                logger.log(
                    f"Run options: {run_options}",
                    step=False,
                    level="DEBUG",
                    verbosity=0,
                )

                steps: list[str] = run_options.pop(
                    "steps", ["run", "ichnos", "summary", "plot"]
                )
                run_dir = run_options.pop("run_dir", None)
                summary_dir = run_options.pop(
                    "summary_dir", join(run_dir, "summaries") if run_dir else None
                )
                for step in steps:
                    match step:
                        case "run":
                            run_dir, export_paths = await run_benchmark(
                                machine_pipeline_runner=machine_pipeline_runner,
                                config_path=join(base_dir, "assets", "nextflow.config"),
                                turbostat_path=join(
                                    base_dir,
                                    "scripts",
                                    "measurement",
                                    "measure_PkgWatt.sh",
                                ),
                                **run_options,
                            )

                            logger.log("Ran pipelines.", step=True)
                            logger.log(
                                f"Pipeline runs: {run_options.get('pipeline_runs')}",
                                step=False,
                                level="DEBUG",
                                verbosity=0,
                            )
                            logger.log(
                                f"Run directory: {run_dir}",
                                step=False,
                                level="DEBUG",
                                verbosity=0,
                            )
                            logger.log(
                                f"Export paths: {export_paths}",
                                step=False,
                                level="DEBUG",
                                verbosity=0,
                            )

                            # Copy background
                            background_dir_run = join(run_dir, "background")
                            if background_files:
                                os.makedirs(background_dir_run, exist_ok=True)
                                for background_file in background_files:
                                    shutil.copy2(background_file, background_dir_run)
                            else:
                                if not os.path.isdir(background_dir_run):
                                    shutil.copytree(background_dir, background_dir_run)

                            logger.log("Copied background folder.", step=True)
                            logger.log(
                                f"Background directory: {background_dir} -> {background_dir_run}",
                                step=True,
                                level="DEBUG",
                                verbosity=0,
                            )

                            # Sanity checking after run; must never abort the run
                            try:
                                sanity_report(run_dir)
                            except Exception:  # noqa: BLE001
                                logger.log(
                                    traceback.format_exc(), level="WARNING", verbosity=2
                                )

                        case "ichnos":
                            assert run_dir, (
                                "Parameter `run_dir` needs to be given when Ichnos+ is started without prior pipeline run."
                            )
                            ichnos_runner = Ichnos_Runner(base_dir)

                            logger.log(
                                f"Calculating ichnos+ estimations in {run_dir}",
                                level="DEBUG",
                                verbosity=0,
                            )
                            ichnos_runner.calculate_emissions(run_dir, verbose=False)

                            logger.log("Estimated with Ichnos+.", step=True)
                            logger.log(
                                f"Ichnos+ estimations calculated for {run_dir}",
                                step=True,
                                level="DEBUG",
                                verbosity=0,
                            )

                        case "summary":
                            assert run_dir, (
                                "Parameter `run_dir` needs to be given when summary is started without prior pipeline run."
                            )
                            summary_dir, _summary_dataframes = (
                                summarize_run_summary_tables(
                                    run_dir, experiment_options["server_name"]
                                )
                            )

                            logger.log("Summarized pipeline.", step=True)
                            logger.log(
                                f"Summary directory: {summary_dir}",
                                step=True,
                                level="DEBUG",
                                verbosity=0,
                            )

                        case "plot":
                            assert summary_dir, (
                                "Parameter `summary_dir` or `run_dir` needs to be given when plotting is started without prior summary run."
                            )
                            plot_summary_box_arrows(summary_dir)

                            logger.log("Added plot.", step=True)

            except Exception:
                logger.log(traceback.format_exc(), level="ERROR", verbosity=2)
                logger.log(
                    "Run options: " + str(run_options), level="DEBUG", verbosity=0
                )
                continue

            logger.log(f"✅ Finished run: {run_options.get('run_name')}")

        # Disconnect from recorder
        await recorder.disconnect()

        logger.log("✅ Experiment finished.")
    except Exception as e:
        logger.log(str(e))
        raise e


if __name__ == "__main__":
    args = parser.parse_args()
    asyncio.run(main(args.experiments, args.start_time, args.password_login))
