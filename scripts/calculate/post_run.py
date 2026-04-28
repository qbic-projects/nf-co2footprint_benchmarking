import json
import os
import re
from subprocess import Popen
from os.path import join
import argparse
from typing import Any

from tqdm.auto import tqdm
import yaml

#from scripts.logging.logging import logger

default_config = """
plugins {{
  id 'nf-co2footprint@1.2.1'
}}

co2footprint {{
    // File parameters
    trace {{
        file = "{outdir}/co2footprint_trace_{timestamp}.txt"
    }}
    summary {{
        enabled = false
    }}
    report {{
        enabled = false
    }}
    provenance {{
        enabled = true
        file = "{outdir}/co2footprint_data_{timestamp}.yaml"
        emissionMetricsOnly = false
    }}

    // Carbon parameters
    location = 'DE'
    pue = 1.0
    machineType = 'local'
}}
"""



def find_files(in_dir: str, target_glob: str) -> list[str]:
    """
    Find files in the input directory that match the target glob pattern.

    Args:
        in_dir: The input directory to search.
        target_glob: The glob pattern to match.
    """
    files = []
    for entry in os.listdir(in_dir):
        in_path = join(in_dir, entry)

        if os.path.isdir(in_path):
            sub_files = find_files(in_path, target_glob)
            files.extend(sub_files)
        elif os.path.isfile(in_path) and re.match(target_glob, entry):
            files.append(in_path)

    return files

def create_function_from_string(expr_str: str, params: list[str]):
    """
    Create a callable function from a string expression and parameter names.

    Args:
        expr_str: The mathematical expression as a string, e.g., "x**2 + 0.1 * x"
        params: List of parameter names, e.g., ["x"]

    Returns:
        A callable function that takes the parameters and evaluates the expression.
    """
    param_str = ', '.join(params)
    return eval(f"lambda {param_str}: {expr_str}")


def modify_session(
        provenance_path: str, out_dir:str,
        mod_function_cpu_str = None, mod_function_cpu_params: dict[str, str] = {},
        mod_function_memory_str = None, mod_function_memory_params: dict[str, str] = {}
    ):
    """
    Modify session level values with given function to calculate energy consumption.
    Only a workaround because the provenance files of the past version can not be read in.
    """
    with open(provenance_path, "r") as file:
        prov_dict: dict[str, Any] = yaml.safe_load(file)
    
    if mod_function_cpu_str is not None:
        mod_function_cpu = create_function_from_string(mod_function_cpu_str, list(mod_function_cpu_params.keys()))
        mod_function_cpu_params = {func_key: prov_dict[trace_key]["value"] for func_key, trace_key in mod_function_cpu_params.items()}
        prov_dict["raw_energy_processor"]["value"] = mod_function_cpu(**mod_function_cpu_params)
    
    if mod_function_memory_str is not None:
        mod_function_memory = create_function_from_string(mod_function_memory_str, list(mod_function_memory_params.keys()))
        mod_function_memory_params = {func_key: prov_dict[trace_key]["value"] for func_key, trace_key in mod_function_memory_params.items()}
        prov_dict["raw_energy_memory"]["value"] = mod_function_memory(**mod_function_memory_params)
    
    prov_dict["energy_consumption"]["value"] = (prov_dict["raw_energy_processor"]["value"] + prov_dict["raw_energy_memory"]["value"])
        
    new_provenance_path = os.path.join(out_dir, os.path.basename(provenance_path))
    with open(new_provenance_path, "w") as file:
        json.dump(prov_dict, file, indent=4)
    

def main(
        in_dir: str, out_path: str = "post_run", target_prefix: str = r"execution_trace_", delimiter: str = "\t",
        mod_function_cpu_str: str|None = None, mod_function_cpu_params: dict[str, str] = {},
        mod_function_memory_str: str|None = None, mod_function_memory_params: dict[str, str] = {}
        ):    
    # Mirror folder structure and get input-output file pairs
    files = find_files(in_dir, target_prefix + r".*")
    print(files)

    for in_path in tqdm(files, desc="Processing files"):
        # Defining output directory
        out_dir = os.path.join(os.path.dirname(in_path), out_path)
        os.makedirs(out_dir, exist_ok=True)

        # Extracting timestamp from filename
        file_name = os.path.basename(in_path)
        file_name = ".".join(file_name.split(".")[:-1])
        timestamp = file_name.removeprefix(target_prefix)

        # Defining config
        config = default_config.format(outdir=out_dir, timestamp=timestamp)
        config_path = os.path.join(out_dir, f"post_run_{timestamp}.config")

        with open(config_path, "w") as f:
            f.write(config)

        print(f"Running post-run processing for {in_path} with config {config_path}...")
        post_run_process = Popen(
            ["nextflow", "plugin", "nf-co2footprint:postRun", "--tracePath", in_path, "--config", config_path, "--delimiter", delimiter],
            cwd=out_dir
        )
        stdout, stderr = post_run_process.communicate()

        provenance_files = find_files(in_dir, r"co2footprint_data_.*")
        
        if mod_function_cpu_str or mod_function_memory_str:
            for provenance_file in provenance_files:
                modify_session(provenance_file, out_dir, mod_function_cpu_str, mod_function_cpu_params, mod_function_memory_str, mod_function_memory_params)

        #logger.log(f"Post-run processing completed for {in_path}. Output written to {out_dir}.", level="INFO", verbosity=1)
        #logger.log(f"Post-run stdout: {stdout}", level="DEBUG", verbosity=0)
        #logger.log(f"Post-run stderr: {stderr}", level="DEBUG", verbosity=0)

# CLI
argparser = argparse.ArgumentParser("Benchmarking summarizer")
argparser.add_argument("-i", "--in_dir")
argparser.add_argument("-o", "--out_path")
argparser.add_argument("-p", "--target_prefix", default=r"execution_trace_")
argparser.add_argument("-d", "--delimiter", default="\t")
argparser.add_argument("-cpu_f", "--mod_function_cpu_str", help="Mathematical expression string for modifying energy values")
argparser.add_argument("-cpu_p", "--mod_function_cpu_params", nargs='+', help="Parameter names for the mod function, e.g., x y", default=["x", r"%cpu"])
argparser.add_argument("-mem_f", "--mod_function_memory_str", help="Mathematical expression string for modifying energy values")
argparser.add_argument("-mem_p", "--mod_function_memory_params", nargs='+', help="Parameter names for the mod function, e.g., x y", default=["y", r"memory"])

if __name__ == "__main__":
    args = argparser.parse_args()

    mod_function_cpu_params = {args.mod_function_cpu_params[i]: args.mod_function_cpu_params[i + 1] for i in range(0, len(args.mod_function_cpu_params), 2)}
    mod_function_memory_params = {args.mod_function_memory_params[i]: args.mod_function_memory_params[i + 1] for i in range(0, len(args.mod_function_memory_params), 2)}

    main(args.in_dir, args.out_path, args.target_prefix, args.delimiter, args.mod_function_cpu_str, mod_function_cpu_params, args.mod_function_memory_str, mod_function_memory_params)
