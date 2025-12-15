"""
Benchmarking script for nf-co2footprint.

Execution:
```bash
python benchmark.py assets/experiments.yaml
```
"""
import traceback
import argparse
import asyncio
import os
from os.path import join, abspath
import shutil
from tqdm.auto import tqdm
import getpass
import subprocess
from datetime import datetime

from scripts.logging.logging import Logger
from scripts.logging.metadata import Metadata_Recorder

from scripts.measure.measuring import test_connection
from scripts.helpers.helper import read_env, format_dict, read_yaml, put_if_absent, merge_on_subset

from scripts.measure.Recorder import Recorder
from scripts.measure.measuring import Runner as Measurement_Runner, modify_threads, modify_plugin_usage

from scripts.calculate.ichnos import Runner as Ichnos_Runner

from scripts.summarize.summaries import summarize_energy_measurements_tables

from scripts.visualize.visualize import plot_summary_box_arrows

# ARGUMENTS
parser = argparse.ArgumentParser("nf-co2footprint benchmark")
parser.add_argument("--experiments")
parser.add_argument("--pipelines")

logger = Logger()
metadata_recorder = Metadata_Recorder()

# Helpers
async def hello_connect(ssh_pass: list[str], user: str, address: str):
    """
    Test the connection to the remote with sshpass.
    """
    process = await test_connection(ssh_pass, user, address)
    stdout, stderr = await process.communicate()
    assert stdout == b"Hello there!\n"
    print(stdout.decode())

async def measure_background(
        machine_pipeline_runner,
        machine_out_dir: str,
        background_name: str = "idle",
        background_cmd: str|None = None,
        testing: bool|None = None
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
            cmd = background_cmd.replace("<background_name>", background_name).replace("<timestamp>", timestamp)
            outfile = [arg for arg in cmd.split() if background_name in arg and timestamp in arg][0]

        export_path = await machine_pipeline_runner.measure_over_time(machine_out_dir, "10m", background_name, cmd, timestamp)

        if not testing:
            background_files.append(export_path)
            # Sleep 10 min to give the workstation time to settle into background
            await asyncio.sleep(10 * 60)

        if outfile:
            machine_pipeline_runner.fetch_remote_files(join(machine_out_dir, background_name), outfile)
            machine_pipeline_runner.clean_remote_files(outfile)
            background_files.append(join(machine_out_dir, background_name, outfile))
    return background_files

async def run_benchmark(
        run_name: str,
        run_version: str,
        machine_pipeline_runner,
        server_name: str,
        machine_out_dir: str,
        pipelines: dict[str, dict],
        remote_run_dir: str,
        remote_nextflow_home: str,
        pipeline_runs: list[dict],
        repetitions: int = 10,
        clean_start: bool = True,
        cores: int = 0,
        threads: int = 0,
        use_plugin: bool = True,
        config_path: str = join(os.path.abspath("."), "assets", "nextflow.config"),
        rapl_measurements: bool = True,
        nextflow_path: str = "nextflow",
        config_additions: str = "",
        rapl_cmd: str = "perf stat -e power/energy-pkg/",
        retries: int = 1
    ) -> tuple[str, list[str]]:
    """
    Run a benchmarking experiment.
    """
    # Supply config
    with open(config_path, "r") as config_file:
        config = config_file.read()
        config = modify_threads(config, threads)
        config = modify_plugin_usage(config, use_plugin)
        config += config_additions

    export_paths = []
    run_out_dir = join(machine_out_dir, run_version, run_name)
    for pipeline_run in pipeline_runs:
        pipeline = pipelines.get(pipeline_run["name"])
        assert isinstance(pipeline, dict)
        pipeline = pipeline.get(pipeline_run.get("test_size", "full"))
        assert isinstance(pipeline, dict)

        pipeline_out = join(run_out_dir, 'pipelines', pipeline["name"])
        if os.path.exists(pipeline_out):
            print(f"Pipeline run with path {pipeline_out} already exists. Skipping. Please move directory to rerun.")
            continue

        if "completed_on" not in pipeline or server_name not in pipeline["completed_on"]:
            print("⚠️ This pipeline did not yet run sucessfully on the selected machine.")

        # Do run and fetch results
        file_globs = ["pipeline_info/execution_trace*"] + ["pipeline_info/co2footprint_trace*"] if use_plugin else [] + ["rapl_energy_*"] if rapl_measurements else []
        fetch_glob = f"{remote_run_dir}/out_{pipeline['name']}/" + "{"+ ",".join(file_globs) + "}"
        failed_repetitions = 0
        for i in tqdm(range(repetitions), "Recording runs"):
            try:
                export_paths.append(
                    await machine_pipeline_runner.measure_pipeline(
                        pipeline, remote_run_dir, remote_nextflow_home, run_out_dir,
                        config, clean_start, cores, threads, rapl_measurements, nextflow_path, rapl_cmd, retries
                    )
                )
                machine_pipeline_runner.fetch_remote_files(join(run_out_dir, 'pipelines', pipeline["name"]), fetch_glob)
                machine_pipeline_runner.clean_remote_files(fetch_glob)
            except Exception as e:
                failed_repetitions += 1
                print(e)
                continue
        if failed_repetitions > 0:
            print(f"There were {failed_repetitions} failed repetitions of {pipeline}")
    
    return run_out_dir, export_paths


def get_env_var(name: str, env: dict):
    return os.environ.get(name) or env.get(name)

async def main(experiments_path: str, pipelines_path:str):
    step = "setup"
    try:
        # Determine environment parameters
        base_dir = abspath(".")

        env = read_env()
        address         = get_env_var("BENCHMARKING_ADDRESS", env)   or input("Address:")
        user            = get_env_var("BENCHMARKING_USER", env)      or input("Username:")
        password        = get_env_var("BENCHMARKING_PASSWORD", env)  or getpass.getpass()
        ssh_pass_path   = get_env_var("BENCHMARKING_SSHPASS", env)   or subprocess.check_output(["which", "sshpass"]).strip().decode()
        ssh_pass_cmd = [ssh_pass_path, "-p", password] 

        
        # Define experiment options
        experiment_options = format_dict(read_yaml(experiments_path), {"address": address, "user": user, "password": password})
        experiment_options = put_if_absent(experiment_options, "measurement_out_dir", join(experiment_options["out_dir"], "measurements"))
        experiment_options = put_if_absent(experiment_options, "machine_out_dir", join(experiment_options["measurement_out_dir"], experiment_options["server_name"]))

        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        metadata_recorder.set_path(join(experiment_options["out_dir"], f"metadata_{timestamp}.tsv"))
        logger.set_path(join(experiment_options["out_dir"], "benchmarking.log"))
        logger.log("Defined environment.", step=True)

        
        # Test connection
        await hello_connect(ssh_pass_cmd, user, address)
        
        logger.log("Tested connection.", step=True)

        # Prepare recording
        recorder = Recorder(device_name="SEM6000", device_address=experiment_options.get("device_address"), testing=experiment_options.get("testing"))
        await recorder.connect_to_meter()
    
        logger.log("Connected to Recorder.", step=True)

        machine_pipeline_runner = Measurement_Runner(recorder, user, address, ssh_pass_cmd)

        logger.log("Defined pipeline runner.", step=True)

        # Obtain runnable pipelines
        pipelines_base = read_yaml(pipelines_path)

        logger.log("Read pipelines.", step=True)

        # EXPERIMENT 0: Measure Idle
        step = "background"
        background_dir = join(experiment_options["machine_out_dir"], experiment_options.get("background_name", "idle"))
        background_files = None
        if experiment_options.get("measure_background", True):
            background_files = await measure_background(
                machine_pipeline_runner=machine_pipeline_runner,
                machine_out_dir=experiment_options["machine_out_dir"],
                background_name=experiment_options.get("background_name", "idle"),
                background_cmd=experiment_options.get("background_cmd"),
                testing=experiment_options.get("testing")
            )

        metadata_recorder.record(step, True, {"background_files": background_files})
        logger.log("Measured background.", step=True)


        # EXPERIMENTS 1-X: Run multiple pipelines
        for run_options in tqdm(experiment_options["runs"], "Completed runs:"):
            try:
                # Fill child with parent options, if missing
                run_options = put_if_absent(run_options, "run_name", experiment_options.get("name"))
                run_options = put_if_absent(run_options, "run_version", experiment_options["version"])
                run_options = merge_on_subset(
                    run_options, experiment_options,
                    ["server_name", "machine_out_dir", "remote_run_dir", "remote_nextflow_home"]
                )

                # Add general options
                run_options = experiment_options["general"] | run_options

                logger.log("Defined run options.", step=True)

                steps: list[str] = run_options.pop("steps", ["run", "ichnos", "summary", "plot"])
                run_dir = run_options.pop("run_dir", None)
                summary_dir = run_options.pop("summary_dir", join(run_dir, "summaries") if run_dir else None)
                for step in steps:
                    match step:
                        case "run":
                            run_dir, export_paths = await run_benchmark(
                                machine_pipeline_runner=machine_pipeline_runner,
                                config_path=join(base_dir, "assets", "nextflow.config"),
                                pipelines=format_dict(pipelines_base, experiment_options | run_options),
                                **run_options
                            )

                            metadata_recorder.record(step, True, {"run_dir": run_dir, "export_paths": export_paths})
                            logger.log("Ran pipelines.", step=True)

                            # Copy background
                            background_dir_run = join(run_dir, "background", experiment_options["background_name"])
                            if background_files:
                                os.makedirs(background_dir_run, exist_ok=True)
                                for background_file in background_files:
                                    shutil.copy2(background_file, background_dir_run)
                            else:
                                if not os.path.isdir(background_dir_run):
                                    shutil.copytree(background_dir, background_dir_run)

                            logger.log("Copied background folder.", step=True)

                        case "ichnos":
                            assert run_dir, "Parameter `run_dir` needs to be given when Ichnos is started without prior pipeline run."
                            ichnos_runner = Ichnos_Runner(base_dir)

                            print(f"Calculating ichnos estimations in {run_dir}")
                            ichnos_runner.calculate_emissions(run_dir, verbose=False)

                            metadata_recorder.record(step, True, {"run_dir": run_dir})
                            logger.log("Estimated with Ichnos.", step=True)

                        case "summary":
                            assert run_dir, "Parameter `run_dir` needs to be given when summary is started without prior pipeline run."
                            summary_dir, summary_dataframes = summarize_energy_measurements_tables(run_dir, run_options["server_name"], experiment_options["background_name"])
                            
                            metadata_recorder.record(step, True, {"summary_dir": summary_dir})
                            logger.log("Summarized pipeline.", step=True)

                        case "plot":
                            assert summary_dir, "Parameter `summary_dir` or `run_dir` needs to be given when plotting is started without prior summary run."
                            plot_summary_box_arrows(summary_dir)

                            metadata_recorder.record(step, True)
                            logger.log("Added plot.", step=True)

            except Exception:
                logger.log(traceback.format_exc(), level="ERROR", verbosity=2)
                logger.log("Run options: " + str(run_options), level="INFO", verbosity=1)
                continue

            logger.log("✅ Run")

        # Disconnect from recorder
        await recorder.disconnect()

        logger.log("✅ Experiment")
    except Exception as e:
        metadata_recorder.record(step, False, {})
        raise e

if __name__ == "__main__":
    args = parser.parse_args()
    asyncio.run(main(args.experiments, args.pipelines))
