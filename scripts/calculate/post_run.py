import os
import re
from subprocess import Popen
from os.path import join
import argparse

from tqdm.auto import tqdm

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

def main(in_dir: str, out_path: str = "post_run", target_prefix: str = r"execution_trace_", delimiter: str = "\t"):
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

        #logger.log(f"Post-run processing completed for {in_path}. Output written to {out_dir}.", level="INFO", verbosity=1)
        #logger.log(f"Post-run stdout: {stdout}", level="DEBUG", verbosity=0)
        #logger.log(f"Post-run stderr: {stderr}", level="DEBUG", verbosity=0)

# CLI
argparser = argparse.ArgumentParser("Benchmarking summarizer")
argparser.add_argument("-i", "--in_dir")
argparser.add_argument("-o", "--out_path")
argparser.add_argument("-p", "--target_prefix", default=r"execution_trace_")
argparser.add_argument("-d", "--delimiter", default="\t")

if __name__ == "__main__":
    args = argparser.parse_args()

    main(args.in_dir, args.out_path, args.target_prefix, args.delimiter)
