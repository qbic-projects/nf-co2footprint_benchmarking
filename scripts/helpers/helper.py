import getpass
import os
import subprocess

import yaml


def get_bechmark_config(env_path: str = ".env") -> dict[str, str]:
    env = read_env(env_path)

    benchmark_config = {}
    benchmark_config["server_name"] = env.get("BENCHMARKING_NAME") or "benchmarking"
    benchmark_config["address"] = env.get("BENCHMARKING_ADDRESS") or input("Address:")
    benchmark_config["user"] = env.get("BENCHMARKING_USER") or input("Username:")
    benchmark_config["ssh_key_path"] = env.get("BENCHMARKING_SSH_KEY_PATH") or input("SSH key_id:")
    benchmark_config["password"] = env.get("BENCHMARKING_PASSWORD") or getpass.getpass()
    benchmark_config["out_dir"] = env.get("BENCHMARKING_OUT") or os.path.join(
        os.environ["HOME"], "EnergyMeasurements", "out"
    )
    benchmark_config["containerization"] = (
        env.get("BENCHMARKING_CONTAINER") or "singularity"
    )
    benchmark_config["device_address"] = env.get("BENCHMARKING_DEVICE") or None

    return benchmark_config


def determine_ssh_pass(password: str, ssh_pass_path: str | None = None) -> list[str]:
    if not ssh_pass_path:
        try:
            ssh_pass_path = (
                subprocess.check_output(["which", "sshpass"]).strip().decode()
            )
        except Exception:
            ssh_pass_path = "/usr/local/bin/sshpass"

    return [ssh_pass_path, "-p", password]


def read_env(env_path: str = ".env") -> dict[str, str]:
    """
    Determines the environement, depending on whether a file is found at `.env`.
    """
    if os.path.isfile(env_path):
        with open(env_path, "r") as env_file:
            env = {}
            for line in env_file:
                split = line.split("=")
                env[split[0].strip()] = split[1].strip()
            return env
    else:
        return {}


def format_dict(mapping, replacements: dict):
    """
    Format all string values containing {} in a dictionary.
    """
    if isinstance(mapping, dict):
        for key, value in mapping.items():
            mapping[key] = format_dict(value, replacements)
    elif isinstance(mapping, list):
        for i, item in enumerate(mapping):
            mapping[i] = format_dict(item, replacements)
    elif isinstance(mapping, str):
        try:
            mapping = mapping.format(**replacements)
        except KeyError:
            pass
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
    if key not in mapping:
        mapping[key] = value
    return mapping


def merge_on_subset(mapping1: dict, mapping2: dict, keys: list) -> dict:
    """
    Merge two dictionaries over a set of keys with the first one taking precedence.
    """
    for key in keys:
        mapping1 = put_if_absent(mapping1, key, mapping2.get(key))
    return mapping1
