import os
import yaml

def determine_environment() -> dict[str, str]|os._Environ:
    """
    Determines the environement, depending on whether a file is found at `.env`.
    """
    if (os.path.isfile('.env')):
        with open(".env", "r") as env_file:
            env = {}
            for line in env_file.readlines():
                split = line.split("=")
                env[split[0].strip()] = split[1].strip()
            return env
    else:
        return os.environ
    

def format_dict(mapping, replacements: dict):
    """
    Format all string values containing {} in a dictionary.
    """
    if isinstance(mapping, dict):
        for key, value in mapping.items():
            mapping[key] = format_dict(value, replacements)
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

def merge_on_subset(mapping1: dict, mapping2: dict, keys: list) -> dict:
    """
    Merge two dictionaries over a set of keys with the first one taking precedence.
    """
    for key in keys:
        mapping1 = put_if_absent(mapping1, key, mapping2.get(key))
    return mapping1