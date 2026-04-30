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
        file = "{outdir}/co2footprint_data_{timestamp}.json"
        emissionMetricsOnly = false
    }}

    // Carbon parameters
    location = 'DE'
    pue = 1.0
    machineType = 'local'

    {other_options}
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


def modify_session(provenance_path: str, out_dir:str, cpu_power_model:str, powerdraw_memory: float, tdp: float):
    """
    Modify session level values with given function to calculate energy consumption.
    Only a workaround because the provenance files of the past version can not be read in.
    """
    new_provenance_path = os.path.join(out_dir, ".".join(os.path.basename(provenance_path).split(".")[:-1] + ["json"]))
    with open(new_provenance_path, "r") as file:
        new_prov: dict[str, Any] = yaml.safe_load(file)
        new_prov["session"] = dict()
    with open(provenance_path, "r") as file:
        prov_dict: dict[str, Any] = yaml.safe_load(file)
    
    cpu_usage = prov_dict["values"][r"%cpu"]["raw"]["value"] / 100
    cpus = prov_dict["values"]["cpus"]["raw"]["value"]
    core_usage = cpu_usage / cpus

    runtime_ms = prov_dict["values"]["realtime"]["raw"]["value"]
    runtime_h = (runtime_ms / (60*60*1000)) 
    
    if cpu_power_model is not None:
        cpu_power_model = cpu_power_model.removeprefix("{").split("->")[-1].removesuffix("}")
        power_model_res = eval(cpu_power_model, dict(coreUsage=core_usage))
        new_prov["session"]["raw_energy_processor"] = runtime_h * cpus * power_model_res
    else:
        new_prov["session"]["raw_energy_processor"] = runtime_h * cpus * tdp * core_usage

    if powerdraw_memory is not None:
        memory = prov_dict["values"]["memory"]["raw"]["value"]
        new_prov["session"]["raw_energy_memory"] = memory / (1000**3) * powerdraw_memory * runtime_h
    else:
        new_prov["session"]["raw_energy_memory"] = prov_dict["values"]["rawEnergyMemory"]["raw"]["value"]
    
    new_prov["session"]["energy_consumption"] = new_prov["session"]["raw_energy_processor"] + new_prov["session"]["raw_energy_memory"]
        
    with open(new_provenance_path, "w") as file:
        json.dump(new_prov, file, indent=4)

def main(
        in_dir: str, out_path: str = "post_run", target_prefix: str = r"execution_trace_", delimiter: str = "\t",
        cpu_power_model:str = "", powerdraw_memory: float = 0.3725, tdp: float = 11.41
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
        other_options = ""
        if (powerdraw_memory):
            other_options += f"\npowerdrawMem = {powerdraw_memory}"
        if (cpu_power_model):
            other_options += f"\ncpuPowerModel = {cpu_power_model}"
        if (tdp):
            other_options += "\nignoreCpuModel = true"
            other_options += f"\npowerdrawCpuDefault = {tdp}"
            
        config = default_config.format(outdir=out_dir, timestamp=timestamp, other_options=other_options)

        config_path = os.path.join(out_dir, f"post_run_{timestamp}.config")

        with open(config_path, "w") as f:
            f.write(config)

        print(f"Running post-run processing for {in_path} with config {config_path}...")
        post_run_process = Popen(
            ["nextflow", "plugin", "nf-co2footprint:postRun", "--tracePath", in_path, "--config", config_path, "--delimiter", delimiter],
            cwd=out_dir
        )
        stdout, stderr = post_run_process.communicate()
        
        if cpu_power_model or powerdraw_memory:
            modify_session(".".join(in_path.replace("execution_trace_", "co2footprint_data_").split(".")[:-1] + ["yaml"]), out_dir, cpu_power_model, powerdraw_memory, tdp)

        #logger.log(f"Post-run processing completed for {in_path}. Output written to {out_dir}.", level="INFO", verbosity=1)
        #logger.log(f"Post-run stdout: {stdout}", level="DEBUG", verbosity=0)
        #logger.log(f"Post-run stderr: {stderr}", level="DEBUG", verbosity=0)

# CLI
argparser = argparse.ArgumentParser("Benchmarking summarizer", usage='uv run python scripts/calculate/post_run.py -i /Users/josuacarl/EnergyMeasurements/out/measurements/firefly/4.1/standard/pipelines/demo -o post_run -p "execution_trace_" -d "," -cpu "{coreUsage -> coreUsage * 10.0}"')
argparser.add_argument("-i", "--in_dir")
argparser.add_argument("-o", "--out_path")
argparser.add_argument("-p", "--target_prefix", default=r"execution_trace_")
argparser.add_argument("-d", "--delimiter", default="\t")
argparser.add_argument("-cpu", "--cpu_power_model")
argparser.add_argument("-mem", "--powerdraw_memory", type=float, default=0.3725)
argparser.add_argument("-tdp", "--tdp", type=float, default=11.41)

#argparser.add_argument("-cpu_f", "--mod_function_cpu_str", help="Mathematical expression string for modifying energy values")
#argparser.add_argument("-cpu_p", "--mod_function_cpu_params", nargs='+', help="Parameter names for the mod function, e.g., x y", default=["x", r"%cpu"])
#argparser.add_argument("-mem_f", "--mod_function_memory_str", help="Mathematical expression string for modifying energy values")
#argparser.add_argument("-mem_p", "--mod_function_memory_params", nargs='+', help="Parameter names for the mod function, e.g., x y", default=["y", r"memory"])

if __name__ == "__main__":
    args = argparser.parse_args()

    main(args.in_dir, args.out_path, args.target_prefix, args.delimiter, args.cpu_power_model, args.powerdraw_memory, args.tdp)
