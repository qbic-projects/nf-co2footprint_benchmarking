import os
import sys
import argparse

from bleak import exc
from tqdm.auto import tqdm

# Ensure project root is on sys.path for package-relative imports
# (when run as a script, sys.path[0] is the script's directory, not the project root)
_scripts_root = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _scripts_root not in sys.path:
    sys.path.insert(0, _scripts_root)

from scripts.logging.logging import logger
from scripts.measurements.Recorder import Recorder
from scripts.helpers.helper import get_bechmark_config, determine_ssh_pass
from scripts.measurements.measure import Runner


def fetch_timestamped(
    root_dir: str,
    remote_root: str,
    target_prefix: str,
    timestamped_file_prefix: str | None,
):
    """
    Fetch timestamped data from remote machines.

    Args:
        root_dir: Directory to start searching timestamps in and copy found files from the remote machine to
        remote_root: Directory to search for the target file (prefix + timestamp), includes sub-directories
        target_prefix: Prefix of files that are searched for on the remote machine
        timestamped_file_prefix: Prefix of files that are matched locally to extract timestamps, defaults to "execution_trace_"
    """
    if not timestamped_file_prefix:
        timestamped_file_prefix = "execution_trace_"

    benchmark_config = get_bechmark_config()

    recorder = Recorder(device_name="", device_address="", testing=True)

    ssh_pass = determine_ssh_pass(benchmark_config["password"])

    runner = Runner(
        recorder, benchmark_config["user"], benchmark_config["address"], ssh_pass
    )

    for root, directories, files in tqdm(os.walk(root_dir)):
        for file in files:
            if file.startswith(timestamped_file_prefix):
                timestamp = ".".join(
                    file.removeprefix(timestamped_file_prefix).split(".")[:-1]
                )
                try:
                    timestamp = "_".join(
                        timestamp.split("_")[:-1]
                    )  # Uncomment to match params.json (does not adhere to set timestamp, but roughly correlates)
                    runner.fetch_remote_files(
                        root, f"{remote_root}**/{target_prefix}*{timestamp}*"
                    )
                except Exception as ignore:
                    pass


# --- CLI --------------------------------------------------------------------
argparser = argparse.ArgumentParser("Benchmarking summarizer")
argparser.add_argument("-ld", "--local_dir")
argparser.add_argument("-rd", "--remote_dir")
argparser.add_argument("-tp", "--target_prefix")
argparser.add_argument("-lp", "--local_prefix")

if __name__ == "__main__":
    args = argparser.parse_args()

    fetch_timestamped(
        args.local_dir, args.remote_dir, args.target_prefix, args.local_prefix
    )
