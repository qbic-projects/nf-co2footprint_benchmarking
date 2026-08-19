#!/usr/bin/env python

import os
import shutil
import subprocess
import sys
from os.path import dirname, join, normpath
from typing import Any

import pandas as pd
import yaml
from tqdm.auto import tqdm

# Ensure project root is on sys.path for package-relative imports
# (when run as a script, sys.path[0] is the script's directory, not the project root)
_scripts_root = normpath(join(dirname(__file__), "..", ".."))
if _scripts_root not in sys.path:
    sys.path.insert(0, _scripts_root)

from scripts.logging.logging import logger


class Runner:
    def __init__(
        self,
        base_dir: str,
        config_path: str | None = None,
        ichnos_dir: str | None = None,
    ) -> None:
        self.base_dir = base_dir
        self.assets_dir = join(base_dir, "assets")
        self.node_config_path = join(self.assets_dir, "node_config_ichnos.json")
        self.config_path = config_path or join(self.assets_dir, "config.yaml")

        # Base paths
        self.ichnos_dir = ichnos_dir or normpath(
            join(base_dir, "dependencies", "ichnos")
        )

        # Commands
        uv_run = ["uv", "run", "python"]
        self.ichnos_emissions_cmd = uv_run + ["-m", "src.scripts.IchnosCF"]
        self.ichnos_nf_convert_cmd = uv_run + ["-m", "src.scripts.NFTracesToIchnos"]

        # Fixed folders
        self.ichnos_trace_dir = join(self.ichnos_dir, "data", "trace")
        os.makedirs(self.ichnos_trace_dir, exist_ok=True)
        self.ichnos_universal_trace_dir = join(self.ichnos_dir, "data", "ichnos_traces")
        os.makedirs(self.ichnos_universal_trace_dir, exist_ok=True)
        self.ichnos_node_path = join(
            self.ichnos_dir, "node_config_models", "nodes.json"
        )
        self.ichnos_output_path = join(self.ichnos_dir, "output")
        os.makedirs(self.ichnos_output_path, exist_ok=True)

    def update(self):
        """
        create/update its .venv
        """
        process = subprocess.Popen(["uv", "sync"], cwd=self.ichnos_dir)
        process.wait()

    def clean(self, file_or_folder):
        if os.path.isfile(file_or_folder):
            os.remove(self.ichnos_node_path)
        elif os.path.isdir(file_or_folder):
            shutil.rmtree(file_or_folder)
            os.makedirs(file_or_folder)

    def cleanup_run(self):
        self.clean(self.ichnos_node_path)
        self.clean(self.ichnos_trace_dir)
        self.clean(self.ichnos_universal_trace_dir)
        self.clean(self.ichnos_output_path)

    def prepare_run(
        self,
        workflow: str,  # name of the Nextflow workflow
        trace_file: str,  # trace file name or path
        machine: str,  # machine ID (used for paths and model name)
        pue: float = 1.0,  # Power Usage Effectiveness of the data center
        model_name: str | None = None,  # custom power model name (optional)
        machine_path: str
        | None = None,  # path to machine measurement folder (optional)
        workflow_path: str | None = None,  # path to workflow folder (optional)
        node_config_file: str | None = None,  # node config JSON (optional)
        config_path: str | None = None,  # base YAML config to update
    ):
        config_path = config_path or self.config_path

        # Fill in default paths if not provided
        machine_path = machine_path or normpath(
            join(self.base_dir, "out", "measurements", machine)
        )
        workflow_path = workflow_path or join(machine_path, workflow)

        out_path = join(workflow_path, f"ichnos_{model_name}")
        os.makedirs(
            out_path, exist_ok=True
        )  # create the output folder if it does not exist

        # Load base config and update with run-specific settings
        with open(config_path, "r") as config_file:
            config = yaml.safe_load(config_file)

        config["pue"] = pue
        config["model-name"] = f"default_{model_name or 'linear'}"

        trace_name = ".".join(os.path.basename(trace_file).split(".")[:-1])
        trace_file = (
            trace_file
            if os.path.isfile(trace_file)
            else join(workflow_path, trace_file)
        )
        shutil.copy(
            trace_file, os.path.join(self.ichnos_trace_dir, f"{trace_name}.csv")
        )
        config["trace"] = trace_name

        node_config_file = node_config_file or self.node_config_path
        shutil.copy(node_config_file, self.ichnos_node_path)

        return config

    def move_run_results(
        self,
        workflow: str,  # name of the Nextflow workflow
        trace_file: str,  # trace file name or path
        machine: str,  # machine ID (used for paths and model name)
        model_name: str | None = None,  # custom power model name (optional)
        machine_path: str
        | None = None,  # path to machine measurement folder (optional)
        workflow_path: str | None = None,  # path to workflow folder (optional)
        config_path: str | None = None,  # base YAML config to update
    ):
        # Fill in default paths if not provided
        machine_path = machine_path or normpath(
            join(self.base_dir, "out", "measurements", machine)
        )
        workflow_path = workflow_path or join(machine_path, workflow)
        config_path = config_path or self.config_path

        # Derive output prefix from the trace filename (e.g. ichnos_2025_09)
        trace_stamp = "_".join(trace_file.removesuffix(".txt").split("_")[-2:])
        out_prefix = f"ichnos_{trace_stamp}"

        # Move files
        out_path = join(workflow_path, f"ichnos_{model_name}")
        for file in os.listdir(self.ichnos_output_path):
            if file.endswith("-detailed-summary.txt"):
                shutil.move(
                    join(self.ichnos_output_path, file),
                    join(out_path, f"{out_prefix}-detailed-summary.txt"),
                )
            elif file.endswith("-summary.txt"):
                shutil.move(
                    join(self.ichnos_output_path, file),
                    join(out_path, f"{out_prefix}-summary.txt"),
                )
            elif file.endswith("-trace.csv"):
                shutil.move(
                    join(self.ichnos_output_path, file),
                    join(out_path, f"{out_prefix}-trace.csv"),
                )

    def convert_nf_traces(self):
        # Run Ichnos+ emission calculation using the config
        process = subprocess.Popen(
            self.ichnos_nf_convert_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.ichnos_dir,
        )
        stdout, stderr = process.communicate()

        if process.returncode != 0:
            logger.log(
                f"❌ Error while executing Ichnos+ with code {process.returncode}:"
                + "\n\nSTDOUT:\n"
                + stdout.decode()
                + "\n\nSTDERR:\n"
                + stderr.decode()
                + "\n",
                level="ERROR",
            )

        return stdout, stderr

    def fix_universal_trace(self, config: dict, machine: str):
        """
        Only needed because Ichnos+ uses `hostname` which does nothing, when you are not on a Kubernetes cluster.
        """
        universal_trace_file = join(
            self.ichnos_universal_trace_dir, f"{config['trace']}.csv"
        )
        df = pd.read_csv(universal_trace_file)
        df["hostname"] = machine
        df.to_csv(universal_trace_file)

    def calculate_emission(
        self,
        config: dict[str, Any] | None = None,  # updated config dict to write (optional)
        config_path: str | None = None,  # path to YAML config file
    ):
        config_path = config_path or self.config_path

        # Write updated config if provided
        if config:
            with open(config_path, "w") as config_file:
                config_file.write(yaml.dump(config))

        # Run Ichnos+ emission calculation using the config
        process = subprocess.Popen(
            self.ichnos_emissions_cmd + ["-c", config_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.ichnos_dir,
        )
        stdout, stderr = process.communicate()

        if process.returncode != 0:
            logger.log(
                f"❌ Error while executing Ichnos+ with code {process.returncode}:"
                + "\n\nSTDOUT:\n"
                + stdout.decode()
                + "\n\nSTDERR:\n"
                + stderr.decode()
                + "\n",
                level="ERROR",
            )

        return stdout, stderr

    def calculate_emissions(
        self,
        measurements_dir: str | None = None,
        model_names: list[str] | None = None,
        pipelines: list[str] | None = None,
        pue: float = 1.0,
        verbose: bool = True,
    ):
        measurements_dir = measurements_dir or normpath(
            join(self.base_dir, "out", "measurements")
        )
        if model_names is None:
            model_names = ["linear", "baseline", "minmax"]

        # Walk through measurements directory
        iterator = (
            tqdm(os.walk(measurements_dir), "Calculating ichnos emissions")
            if verbose
            else os.walk(measurements_dir)
        )
        for root, folders, files in iterator:
            # Skip directory, if no execution trace file is found
            trace_files = [file for file in files if file.startswith("execution_trace")]
            if not trace_files:
                continue

            # Extract workflow and machine names from the folder structure
            run_path, workflow = os.path.split(
                root
            )  # e.g. ...machine/version/run/pipelines/workflow
            pipelines_path, _ = os.path.split(run_path)
            version_path, _run = os.path.split(pipelines_path)  # e.g. .../run
            machine_path, _version = os.path.split(version_path)  # e.g. .../version
            _measurements_path, machine = os.path.split(
                machine_path
            )  # e.g. .../machine

            # Skip if a pipeline filter was given and this workflow is not in it
            if pipelines is not None and workflow not in pipelines:
                continue

            # For every trace file and every model name
            trace_iterator = tqdm(trace_files, f"in {root}") if verbose else trace_files
            for trace_file in trace_iterator:
                # Include this if the execution trace files are in tabular format
                # pd.read_csv(join(root, trace_file), sep="\t").to_csv(join(root, trace_file))
                for model_name in model_names:
                    # Clean any remaining files that could interfere with next run
                    self.cleanup_run()

                    # build a config dictionary for this machine/workflow/trace and model
                    config = self.prepare_run(
                        workflow=workflow,
                        trace_file=trace_file,
                        machine=machine,
                        pue=pue,
                        model_name=model_name,
                        machine_path=machine_path,
                        workflow_path=root,
                    )

                    # Convert nf-trace files to universal trace
                    stdout, stderr = self.convert_nf_traces()
                    self.fix_universal_trace(config, machine)

                    # run the Ichnos+ emission calculation
                    _stdout, _stderr = self.calculate_emission(config, self.config_path)

                    # Move results to corect folder
                    self.move_run_results(
                        workflow=workflow,
                        trace_file=trace_file,
                        machine=machine,
                        model_name=model_name,
                        machine_path=machine_path,
                        workflow_path=root,
                    )


# CLI
import argparse


def main(
    measurements_dir: str | None = None,
    model_names: list[str] | None = None,
    pipelines: list[str] | None = None,
    pue: float = 1.0,
    verbose: bool = True,
    base_dir: str | None = None,
):
    base_dir = base_dir or normpath(join(dirname(__file__), "..", ".."))
    runner = Runner(base_dir=base_dir)
    runner.calculate_emissions(
        measurements_dir=measurements_dir,
        model_names=model_names or ["linear", "baseline", "minmax"],
        pipelines=pipelines,
        pue=pue,
        verbose=verbose,
    )


argparser = argparse.ArgumentParser(
    "ichnos",
    usage="uv run python scripts/calculation/ichnos.py --measurements-dir out/measurements/firefly/4.1/standard/pipelines",
)
argparser.add_argument(
    "--measurements-dir", help="Root directory to walk for execution traces"
)
argparser.add_argument(
    "--model-names",
    nargs="+",
    default=["linear", "baseline", "minmax"],
    help="Power model names to use",
)
argparser.add_argument(
    "--pipelines", nargs="+", help="Only process these pipelines (e.g. demo detaxizer)"
)
argparser.add_argument(
    "--pue", type=float, default=1.0, help="Power Usage Effectiveness"
)
argparser.add_argument("--base-dir", help="Project root (auto-detected if omitted)")
argparser.add_argument(
    "--verbose", action="store_true", default=True, help="Show progress bars"
)
argparser.add_argument("--no-verbose", action="store_false", dest="verbose")

if __name__ == "__main__":
    args = argparser.parse_args()
    main(**vars(args))
