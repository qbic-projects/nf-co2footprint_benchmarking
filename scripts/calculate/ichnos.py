#!/usr/bin/env python

from typing import Any
import os
from os.path import join, normpath
import yaml
import subprocess
from tqdm.auto import tqdm

class Runner:    
    def __init__(
            self,
            base_dir: str,
            config_path: str | None = None,
            ichnos_dir: str | None = None,
        ) -> None:
        self.base_dir = base_dir
        self.config_path = config_path or join(base_dir, "assets", "config.yaml")
        self.ichnos_dir = ichnos_dir or normpath(join(base_dir, "dependencies", "ichnos"))
        self.ichnos_python_path = join(self.ichnos_dir, ".venv", "bin", "python")  # python from that venvs
        self.ichnos_emissions_cmd = [self.ichnos_python_path, self.ichnos_dir, "calculate-emissions"]


    def update(self):
        """
        create/update its .venv
        """
        process = subprocess.Popen(["uv", "sync"], cwd=self.ichnos_dir)
        process.wait()


    def define_config(
        self,
        workflow: str,  # name of the Nextflow workflow
        trace_file: str,  # trace file name or path
        machine: str,  # machine ID (used for paths and model name)
        pue: float = 1.0,  # Power Usage Effectiveness of the data center
        model_name: str | None = None,  # custom power model name (optional)
        machine_path: str | None = None,  # path to machine measurement folder (optional)
        workflow_path: str | None = None,  # path to workflow folder (optional)
        node_config_file: str | None = None,  # node config JSON (optional),
        config_path: str | None = None  # base YAML config to update
    ):
        # Fill in default paths if not provided
        machine_path = machine_path or normpath(join(self.base_dir, "out", "measurements", machine))
        workflow_path = workflow_path or join(machine_path, workflow)
        config_path = config_path or self.config_path

        out_path = join(workflow_path, f"ichnos_{model_name}" or "ichnos")
        os.makedirs(out_path, exist_ok=True)  # create the output folder if it does not exist

        node_config_file = node_config_file or join(machine_path, "node_config_ichnos.json")
        model_name = f"{machine}_default_{model_name or 'linear'}"

        # Allow trace_file to be a full path or just a filename
        trace_file = (trace_file if os.path.isfile(trace_file) else join(workflow_path, trace_file))

        # Load base config and update with run-specific settings
        with open(config_path, "r") as config_file:
            config = yaml.safe_load(config_file)

        config["workflow-name"] = workflow
        config["trace-file"] = trace_file
        config["node-config-file"] = node_config_file
        config["model-name"] = model_name
        config["out-folder"] = out_path
        config["pue"] = pue

        # Derive output prefix from the trace filename (e.g. ichnos_2025_09)
        trace_stamp = "_".join(trace_file.removesuffix(".txt").split("_")[-2:])
        config["out-file-prefix"] = f"ichnos_{trace_stamp}"

        return config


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

        # Run Ichnos emission calculation using the config
        print(f"Executing {' '.join(self.ichnos_emissions_cmd + ['-c', config_path])}...")
        process = subprocess.Popen(self.ichnos_emissions_cmd + ["-c", config_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        stdout, stderr = process.communicate()
        
        if process.returncode != 0:
            print(f"❌ Error while executing Ichnos with code {process.returncode}:")
            print("\nSTDOUT:\n" + stdout.decode())
            print("\nSTDERR:\n" + stderr.decode())
            print("\n")

        return stdout, stderr


    def calculate_emissions(
            self,
            measurements_dir: str | None = None,
            model_names: list[str] = ["linear", "baseline", "minmax"],
        ):
        measurements_dir = measurements_dir or normpath(join(self.base_dir, "out", "measurements"))

        # Walk through measurements directory
        for root, folders, files in tqdm(os.walk(measurements_dir), "Calculating ichnos emissions"):
            
            # Skip directory, if no execution trace file is found
            trace_files = [file for file in files if file.startswith("execution_trace")]
            if not trace_files:
                continue

            # Extract workflow and machine names from the folder structure
            head_path, workflow = os.path.split(root)  # e.g. .../machine/workflow
            head_path, machine = os.path.split(head_path)  # e.g. .../machine

            # For every trace file and every model name
            for trace_file in tqdm(trace_files, f"in {root}"):
                for model_name in model_names:
                    # build a config dictionary for this machine/workflow/trace and model
                    config = self.define_config(
                        workflow=workflow,
                        trace_file=trace_file,
                        machine=machine,
                        model_name=model_name,
                    )
                    # run the Ichnos emission calculation
                    stdout, stderr = self.calculate_emission(config, self.config_path)