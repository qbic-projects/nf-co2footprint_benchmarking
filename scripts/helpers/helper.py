import os

def determine_environment() -> dict[str, str]|os._Environ:
    """
    Determines the environement, depending on whether a file is found at `../.env`.
    """
    if (os.path.isfile('../.env')):
        with open("../.env", "r") as env_file:
            env = {}
            for line in env_file.readlines():
                split = line.split("=")
                env[split[0].strip()] = split[1].strip()
            return env
    else:
        return os.environ