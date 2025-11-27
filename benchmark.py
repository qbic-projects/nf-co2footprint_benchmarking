"""
Benchmarking script for nf-co2footprint.

Execution:
```bash
python benchmark.py assets/experiments.yaml
```
"""
import argparse
import asyncio
import os
from os.path import join, abspath
from tqdm.auto import tqdm
import getpass
import subprocess
import yaml

from scripts.measure.measuring import test_connection
from scripts.helpers.helper import determine_environment

from scripts.measure.Recorder import Recorder
from scripts.measure.measuring import Runner as Measurement_Runner, modify_threads, modify_plugin_usage

from scripts.calculate.ichnos import Runner as Ichnos_Runner

# ARGUMENTS
parser = argparse.ArgumentParser("nf-co2footprint benchmark")
parser.add_argument("experiments", nargs=1)

# Helpers
async def hello_connect(ssh_pass: list[str], user: str, address: str):
    """
    Test the connection to the remote with sshpass.
    """
    process = await test_connection(ssh_pass, user, address)
    stdout, stderr = await process.communicate()
    assert stdout == b"Hello there!\n"
    print(stdout.decode())

def format_dict(mapping, replacements: dict):
    """
    Format all string values containing {} in a dictionary.
    """
    if isinstance(mapping, dict):
        for key, value in mapping.items():
            key = format_dict(key, replacements)
            value = format_dict(value, replacements)
    elif isinstance(mapping, list):
        for item in mapping:
            item = format_dict(item, replacements)
    elif isinstance(mapping, str):
        mapping = mapping.format(**replacements)
    return mapping
            

def read_yaml(file_path: str) -> dict:
    """
    Read a yaml as a dictionary.
    """
    with open(file_path) as file:
        mapping = yaml.safe_load(file)
    assert isinstance(mapping, dict)
    return mapping

def put_if_absent(mapping: dict, key, value) -> dict:
    """
    Add a value if not already present to a dictionary.
    """
    if (key not in mapping):
        mapping[key] = value
    return mapping

async def measure_idle(
        machine_pipeline_runner,
        machine_out_dir: str,
        background_name: str = "idle",
        background_cmd: str|None = None
    ):
    """
    Measure the idle power consumption of a machine, when a single or no command is run.
    """
    for i in tqdm(range(3)):
        await machine_pipeline_runner.measure_over_time(machine_out_dir, "10m", background_name, background_cmd)
        await asyncio.sleep(20*60)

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
    ) -> list[str]:
    """
    Run a benchmarking experiment.
    """
    # Supply config
    with open(config_path, "r") as config_file:
        config = config_file.read()
        config = modify_threads(config, threads)
        config = modify_plugin_usage(config, use_plugin)

    export_paths = []
    run_out_dir = join(machine_out_dir, run_version, run_name)
    for pipeline_run in pipeline_runs:
        pipeline = pipelines.get(pipeline_run["name"])
        assert isinstance(pipeline, dict)
        pipeline = pipeline.get(pipeline_run.get("test_size", "full"))
        assert isinstance(pipeline, dict)

        pipeline_out = join(run_out_dir, pipeline["name"])
        if os.path.exists(pipeline_out):
            print(f"Pipeline run with path {pipeline_out} already exists. Skipping. Please move directory to rerun.")
            continue

        print(f"Testing {pipeline}:")
        if "completed_on" not in pipeline or server_name not in pipeline["completed_on"]:
            print("⚠️ This pipeline did not yet run sucessfully on the selected machine.")

        # Do run and fetch results
        fetch_glob = f"{remote_run_dir}/out_{pipeline['name']}/" + "{pipeline_info/co2footprint_trace*,pipeline_info/execution_trace*,perf_energy*}"
        for i in tqdm(range(repetitions), "Recording:"):
            export_paths.append(await machine_pipeline_runner.measure_pipeline(pipeline, remote_run_dir, remote_nextflow_home, run_out_dir, config, clean_start, cores, rapl_measurements, nextflow_path))
            machine_pipeline_runner.fetch_remote_files(machine_out_dir, pipeline, fetch_glob)
    
    return export_paths


async def main(experiments_path: str):
    base_dir = abspath(".")

    # Determine environment parameters
    env = determine_environment()
    address         = env.get("BENCHMARKING_ADDRESS")   or input("Address:")
    user            = env.get("BENCHMARKING_USER")      or input("Username:")
    password        = env.get("BENCHMARKING_PASSWORD")  or getpass.getpass()
    ssh_pass_path   = env.get("BENCHMARKING_SSHPASS")   or subprocess.check_output(["which", "sshpass"]).strip().decode()
    ssh_pass_cmd = [ssh_pass_path, "-p", password] 
    
    # Define run options
    experiment_options = format_dict(read_yaml(experiments_path), {"address": address, "user": user, "password": password})
    experiment_options = put_if_absent(experiment_options, "measurement_out_dir", join(experiment_options["out_dir"], "measurements"))
    experiment_options = put_if_absent(experiment_options, "machine_out_dir", join(experiment_options["measurement_out_dir"], experiment_options["server_name"]))
    
    # Test connection
    await hello_connect(ssh_pass_cmd, user, address)
    
    # Prepare recording
    recorder = Recorder(device_name="SEM6000", device_address=experiment_options["device_address"])
    meter = await recorder.connect_to_meter()

    machine_pipeline_runner = Measurement_Runner(recorder, user, address, ssh_pass_cmd)

    # Obtain runnable pipelines
    pipelines_base = read_yaml(base_dir)


    # EXPERIMENT 0: Measure Idle
    await measure_idle(
        machine_pipeline_runner=machine_pipeline_runner,
        machine_out_dir=experiment_options["machine_out_dir"],
        background_name=experiment_options["background_name"],
        background_cmd=experiment_options["background_cmd"],
    )


    # EXPERIMENTS 1-X: Run multiple pipelines
    for run_options in experiment_options["runs"].items():
        # Fill child with parent options, if missing
        run_options = put_if_absent(run_options, "server_name", experiment_options["server_name"])
        run_options = put_if_absent(run_options, "run_name", experiment_options.get("name"))
        run_options = put_if_absent(run_options, "run_version", experiment_options["version"])
        run_options = put_if_absent(run_options, "machine_out_dir", experiment_options["machine_out_dir"])
        run_options = put_if_absent(run_options, "remote_run_dir", experiment_options["remote_run_dir"])
        run_options = put_if_absent(run_options, "remote_nextflow_path", experiment_options["remote_nextflow_path"])

        export_paths = await run_benchmark(
            machine_pipeline_runner=machine_pipeline_runner,
            config_path=join(base_dir, "assets", "nextflow.config"),
            pipelines=format_dict(pipelines_base, run_options),
            **run_options
        )


    # Disconnect from recorder
    await recorder.disconnect()

    # Run ichnos
    ichnos_runner = Ichnos_Runner(base_dir)
    ichnos_runner.calculate_emissions(experiment_options["machine_out_dir"])

if __name__ == "__main__":
    args = parser.parse_args()
    _ = main(args.experiments)