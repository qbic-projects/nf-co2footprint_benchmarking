import argparse
import os
import sys

from tqdm.auto import tqdm

# Ensure project root is on sys.path for package-relative imports
# (when run as a script, sys.path[0] is the script's directory, not the project root)
_scripts_root = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _scripts_root not in sys.path:
    sys.path.insert(0, _scripts_root)

from scripts.helpers.helper import determine_ssh_pass, get_bechmark_config
from scripts.measurement.measuring import Runner
from scripts.measurement.Recorder import Recorder


def fetch_timestamped(
    root_dir: str,
    remote_root: str,
    target_prefix: str,
    timestamped_file_prefix: str | None,
    resolution: int = 6,
):
    """
    Fetch timestamped data from remote machines.

    Args:
        root_dir: Directory to start searching timestamps in and copy found files from the remote machine to
        remote_root: Directory to search for the target file (prefix + timestamp), includes sub-directories
        target_prefix: Prefix of files that are searched for on the remote machine
        timestamped_file_prefix: Prefix of files that are matched locally to extract timestamps, defaults to "execution_trace_"
        resolution: Number of positions in timestamp that must match (6 includes year, month, day, hour, minute, second)
    """
    if not timestamped_file_prefix:
        timestamped_file_prefix = "execution_trace_"

    benchmark_config = get_bechmark_config()

    recorder = Recorder(device_name="", device_address="", testing=True)

    if benchmark_config["password"]:
        ssh_pass = determine_ssh_pass(benchmark_config["password"])
    else:
        ssh_pass = []

    runner = Runner(
        recorder, benchmark_config["user"], benchmark_config["address"], benchmark_config["password"], benchmark_config['ssh_key_path'], ssh_pass
    )

    for root, directories, files in tqdm(os.walk(root_dir)):
        for file in files:
            if file.startswith(timestamped_file_prefix):
                timestamp = ".".join(
                    file.removeprefix(timestamped_file_prefix).split(".")[:-1]
                )

                timestamp_parts = timestamp.replace("_", "-").split("-")[:resolution]
                
                timestamp = "_".join(
                    [
                        "-".join( timestamp_parts[:3] ),
                        "-".join( timestamp_parts[3:resolution] )
                    ]
                )

                runner.fetch_remote_files(
                    root, [f"{remote_root}/**{target_prefix}*{timestamp}*"]
                )


def fetch_timestamp(
    target_dir: str,
    remote_dir: str,
    timestamp: str,
):
    """
    Fetch timestamped data from remote machines.

    Args:
        root_dir: Directory to start searching timestamps in and copy found files from the remote machine to
        remote_root: Directory to search for the target file (prefix + timestamp), includes sub-directories
        target_prefix: Prefix of files that are searched for on the remote machine
        timestamped_file_prefix: Prefix of files that are matched locally to extract timestamps, defaults to "execution_trace_"
    """
    benchmark_config = get_bechmark_config()

    recorder = Recorder(device_name="", device_address="", testing=True)

    if benchmark_config["password"]:
        ssh_pass = determine_ssh_pass(benchmark_config["password"])
    else:
        ssh_pass = []

    runner = Runner(
        recorder, benchmark_config["user"], benchmark_config["address"], benchmark_config["password"], benchmark_config['ssh_key_path'], ssh_pass
    )

    runner.fetch_remote_files(
        target_dir, [f"{remote_dir}/**/*{timestamp}*"]
    )


# --- CLI --------------------------------------------------------------------
argparser = argparse.ArgumentParser("Benchmarking summarizer")
argparser.add_argument("-ld", "--local_dir")
argparser.add_argument("-rd", "--remote_dir")
argparser.add_argument("-tp", "--target_prefix", default="")
argparser.add_argument("-lp", "--local_prefix", default="wattmeter_")
argparser.add_argument("-ts", "--timestamp")
argparser.add_argument("-rs", "--resolution", default=6, type=int)

if __name__ == "__main__":
    args = argparser.parse_args()

    if args.timestamp:
        fetch_timestamp(args.local_dir, args.remote_dir, args.timestamp)
    else:
        fetch_timestamped(
            args.local_dir, args.remote_dir, args.target_prefix, args.local_prefix, args.resolution
        )
