"""
Re-run nf-co2footprint on stored execution traces and patch session values.

This script is a helper for running the plugin's ``postRun`` command on
existing Nextflow execution traces. The post-run command writes a new JSON
provenance file. After that, this script optionally reconstructs a simplified
``session`` block inside that JSON using values from the original provenance
file plus alternative CPU / memory power assumptions.

Important distinction:
- original provenance beside the pipeline outputs: ``.yaml`` (older plugin
  versions) or RO-Crate-style ``.json`` (newer plugin versions)
- new post-run provenance written by this script: JSON

The patched ``session`` values in the JSON are therefore derived from the
original provenance inputs, not copied from the post-run JSON itself.
"""

import argparse
import csv
import json
import os
import re
import sys
from os.path import join
from subprocess import Popen
from typing import Any

import numpy as np
import yaml
from tqdm.auto import tqdm

# Ensure project root is on sys.path for package-relative imports
# (when run as a script, sys.path[0] is the script's directory, not the project root)
_scripts_root = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _scripts_root not in sys.path:
    sys.path.insert(0, _scripts_root)

from scripts.summarization.summarize import (
    LenientSafeLoader,
    _normalize_ro_crate_session,
)

PLUGIN_ID = "nf-co2footprint@1.4.0"

default_config = """
plugins {{
  id '{plugin_id}'
}}

co2footprint {{
    // File parameters
    trace {{
        enabled = true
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


def format_scaled(value: float, unit: str) -> str:
    """
    Format numeric values into a compact human-readable string.
    """
    if unit == "B":
        if value >= 1e9:
            return f"{value / 1e9:.1f} GB"
        if value >= 1e6:
            return f"{value / 1e6:.1f} MB"
        if value >= 1e3:
            return f"{value / 1e3:.0f} KB"
        return f"{value:.0f} B"

    if unit == "Wh":
        if value < 1.0:
            return f"{value * 1e3:.2f} mWh"
        return f"{value:.2f} Wh"

    if unit == "g":
        if value < 1.0:
            return f"{value * 1e3:.2f} mg"
        return f"{value:.2f} g"

    if unit == "W":
        return f"{value:.2f} W"

    if unit == "gCO₂e/kWh":
        return f"{value:.2f} gCO₂e/kWh"

    return str(value)


def session_value(
    value: Any,
    unit: str = "",
    readable: str | None = None,
    value_type: str = "Number",
    description: str | None = None,
) -> dict[str, Any]:
    """
    Build a session entry that mirrors the raw/readable structure used in the
    original YAML provenance.
    """
    raw: dict[str, Any] = {
        "value": value,
        "type": value_type,
        "unit": unit,
        "scale": "",
    }
    if description is not None:
        raw["description"] = description

    if readable is None:
        if isinstance(value, (int, float)) and unit:
            readable = format_scaled(float(value), unit)
        else:
            readable = str(value)

    return {"raw": raw, "readable": readable}


def passthrough_session_value(
    values: dict, key: str, unit_default: str, type_default: str
) -> dict[str, Any]:
    """
    Carry a raw/readable session field through unchanged from the original YAML provenance.
    """
    entry = values[key]
    raw = entry["raw"]
    return session_value(
        raw["value"],
        unit=raw.get("unit", unit_default),
        readable=entry["readable"],
        value_type=raw.get("type", type_default),
    )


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


def fit_cpu_power_model(
    ts_dir: str, machine: str, degree: int = 1, proportional_idle: bool = False
) -> str:
    """
    Fit a polynomial CPU power model from turbostress CSV files.

    Reads ts-{machine}-1.csv, ts-{machine}-2.csv, ts-{machine}-3.csv from ts_dir,
    averages CPUStress PkgWatt readings across the three iterations, divides by
    thread count to get per-core watts, and fits a polynomial of `degree` to
    coreUsage [0–1] vs watts-per-core.

    If proportional_idle is True, the idle (load=0) power is redistributed
    proportionally to coreUsage before fitting: y_prop = y - y_idle + y_idle * coreUsage.
    This matches the proportional-idle-attribution spline used elsewhere for RAPL/
    turbostress comparisons (see plot_power_model_curves), and is appropriate for a
    model meant to attribute power fairly to workflows sharing a cluster node, rather
    than assuming (as Ichnos+ does) that a job owns the whole machine's idle draw.

    Returns a Groovy-style closure string compatible with the cpu_power_model
    argument, e.g. "{coreUsage -> 1.234*coreUsage**2 + 5.678*coreUsage + 0.910}".
    """
    load_watts: dict[int, list[float]] = {}
    threads: int | None = None

    for iteration in range(1, 4):
        path = os.path.join(ts_dir, f"ts-{machine}-{iteration}.csv")
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                load = int(row["load"])
                if threads is None and row["test"] == "CPUStress":
                    threads = int(row["threads"])
                # Use CPUStress for loads 0–90; replace 100% with the maximize row
                # (matches ichnos FitPowerModels behaviour: stress --maximize gives a
                # more aggressive 100%-load reading than CPUStress alone)
                if (
                    row["test"] == "CPUStress"
                    and load < 100
                    or row["test"] == "maximize"
                    and load == 100
                ):
                    load_watts.setdefault(load, []).append(float(row["PkgWatt"]))

    if threads is None:
        raise ValueError(
            f"No CPUStress rows found in turbostress files for machine '{machine}'"
        )
    if proportional_idle and 0 not in load_watts:
        raise ValueError(
            f"proportional_idle requires a load=0 reading, none found for machine '{machine}'"
        )

    loads = sorted(load_watts)
    x = np.array([l / 100.0 for l in loads])
    y = np.array([sum(load_watts[l]) / len(load_watts[l]) / threads for l in loads])
    if proportional_idle:
        y_idle = y[loads.index(0)]
        y = y - y_idle + y_idle * x
    coeffs = np.polyfit(x, y, degree)

    terms = []
    for i, c in enumerate(coeffs):
        power = degree - i
        if power == 0:
            terms.append(f"{c:.6f}")
        elif power == 1:
            terms.append(f"{c:.6f}*coreUsage")
        else:
            terms.append(f"{c:.6f}*coreUsage**{power}")

    return "{coreUsage -> " + " + ".join(terms) + "}"


def modify_session(
    provenance_path: str,
    out_dir: str,
    cpu_power_model: str,
    powerdraw_memory: float,
    tdp: float,
):
    """
    Rebuild the session values in the post-run JSON provenance file.

    Workflow:
    1. Read the freshly generated JSON provenance file from ``out_dir``.
    2. Read the original YAML provenance file from ``provenance_path``.
    3. Compute replacement session-level energy values from the original YAML
       plus the supplied CPU / memory power assumptions.
    4. Write those derived values into ``new_prov["session"]`` in the JSON.

    Notes on the current model:
    - CPU energy is reconstructed from runtime, CPU usage, CPU count, and
      either a Groovy-style power model or a default TDP-like fallback.
    - Memory energy is reconstructed from requested memory (stored in bytes in
      the YAML), converted to decimal GB, multiplied by ``powerdraw_memory``,
      and then scaled by runtime in hours.
    - ``session`` is written using a raw/readable structure so it can later be
      summarized in the same way as the original YAML provenance.
    """
    new_provenance_path = os.path.join(
        out_dir, ".".join(os.path.basename(provenance_path).split(".")[:-1] + ["json"])
    )
    with open(new_provenance_path, "r") as file:
        new_prov: dict[str, Any] = json.load(file)
        new_prov["session"] = {}

    # Original provenance is either the older per-task YAML (data under
    # "values") or the newer RO-Crate-style JSON (data on the top-level
    # object itself). LenientSafeLoader tolerates unknown Groovy/Java YAML
    # tags (e.g. GString) and parses plain JSON just as well as YAML.
    with open(provenance_path, "r") as file:
        info: dict[str, Any] = yaml.load(file, Loader=LenientSafeLoader)

    values = info["values"] if "values" in info else _normalize_ro_crate_session(info)

    # Session-level usage inputs come from the original YAML provenance.
    cpu_usage_pct = values["cpuUsage"]["raw"]["value"]
    cpu_usage = cpu_usage_pct / 100
    cpus = values["cpus"]["raw"]["value"]
    core_usage = cpu_usage / cpus

    runtime_ms = values["realtime"]["raw"]["value"]
    runtime_h = runtime_ms / (60 * 60 * 1000)
    carbon_intensity = values["ci"]["raw"]["value"]

    if cpu_power_model:
        # The CPU power model is passed as a Groovy-style closure string
        # such as "{coreUsage -> coreUsage * 10.0}". Here we strip the wrapper
        # and evaluate only the expression part in Python with `coreUsage`
        # available as a variable.
        cpu_power_model = (
            cpu_power_model.removeprefix("{").split("->")[-1].removesuffix("}")
        )
        power_model_res = eval(cpu_power_model, {"coreUsage": core_usage})
        new_prov["session"]["raw_energy_processor"] = runtime_h * cpus * power_model_res
    elif tdp is not None:
        power_model_res = tdp * core_usage
        new_prov["session"]["raw_energy_processor"] = runtime_h * cpus * power_model_res
    else:
        raise ValueError(
            "modify_session requires either a cpu_power_model or a tdp value"
        )

    if powerdraw_memory is not None:
        # The session memory value in the YAML is stored in bytes. Convert it to
        # decimal GB before applying a memory power draw in W/GB and scaling by
        # runtime in hours to obtain Wh.
        memory = values["memory"]["raw"]["value"]
        new_prov["session"]["raw_energy_memory"] = (
            memory / (1000**3) * powerdraw_memory * runtime_h
        )
    else:
        memory = values["memory"]["raw"]["value"]
        new_prov["session"]["raw_energy_memory"] = values["rawEnergyMemory"]["raw"][
            "value"
        ]

    new_prov["session"]["energy_consumption"] = (
        new_prov["session"]["raw_energy_processor"]
        + new_prov["session"]["raw_energy_memory"]
    )
    new_prov["session"]["CO2e"] = (
        new_prov["session"]["energy_consumption"] * carbon_intensity / 1000
    )

    # Replace the temporary numeric fields with a richer block that contains the
    # fields expected by later session summarization logic.
    session_energy_cpu = new_prov["session"]["raw_energy_processor"]
    session_energy_memory = new_prov["session"]["raw_energy_memory"]
    session_energy_total = new_prov["session"]["energy_consumption"]
    session_co2e = new_prov["session"]["CO2e"]

    # A run that crashed before writing a final status leaves this field out
    # of the original provenance entirely (see e.g. nf-co2footprint session
    # records for aborted parallel runs); fall back to "UNKNOWN" rather than
    # failing the whole batch over one bad replicate.
    status_entry = values.get("status", {}).get(
        "raw", {"value": "UNKNOWN", "type": "str"}
    )
    new_prov["session"] = {
        "status": session_value(
            status_entry["value"],
            readable=values.get("status", {}).get("readable", status_entry["value"]),
            value_type=status_entry.get("type", "str"),
        ),
        "duration": passthrough_session_value(values, "duration", "ms", "Duration"),
        "realtime": passthrough_session_value(values, "realtime", "ms", "Duration"),
        "cpuUsage": passthrough_session_value(values, "cpuUsage", "", "Percentage"),
        "cpus": passthrough_session_value(values, "cpus", "", "Number"),
        "memory": session_value(
            memory,
            unit="B",
            readable=format_scaled(float(memory), "B"),
            value_type=values["memory"]["raw"].get("type", "Bytes"),
        ),
        "peak_rss": passthrough_session_value(values, "peak_rss", "B", "Bytes"),
        "peak_vmem": passthrough_session_value(values, "peak_vmem", "B", "Bytes"),
        "read_bytes": passthrough_session_value(values, "read_bytes", "B", "Bytes"),
        "write_bytes": passthrough_session_value(values, "write_bytes", "B", "Bytes"),
        "ci": session_value(
            carbon_intensity,
            unit="gCO₂e/kWh",
            readable=values["ci"]["readable"],
            value_type=values["ci"]["raw"].get("type", "Number"),
        ),
        "powerdrawCPU": session_value(
            power_model_res,
            unit="W",
            readable=format_scaled(float(power_model_res), "W"),
        ),
        "rawEnergyProcessor": session_value(
            session_energy_cpu, unit="Wh", value_type="Number"
        ),
        "rawEnergyMemory": session_value(
            session_energy_memory, unit="Wh", value_type="Number"
        ),
        "energy": session_value(session_energy_total, unit="Wh", value_type="Number"),
        "co2e": session_value(session_co2e, unit="g", value_type="Number"),
    }

    with open(new_provenance_path, "w") as file:
        json.dump(new_prov, file, indent=4)


def main(
    in_dir: str,
    out_path: str = "post_run",
    target_prefix: str = r"execution_trace_",
    delimiter: str = ",",
    cpu_power_model: str = "",
    powerdraw_memory: float = 0.3725,
    tdp: float | None = None,
    plugin_id: str = PLUGIN_ID,
):
    """
    Run the nf-co2footprint post-run command for all matching trace files below
    ``in_dir`` and write results into mirrored subdirectories under ``out_path``.

    For each execution trace this creates:
    - a post-run config file
    - a JSON provenance file produced by ``nf-co2footprint:postRun``
    - optionally, a patched ``session`` block inside that JSON via
      :func:`modify_session`
    """
    # Resolve to absolute paths up front: the postRun subprocess is launched with
    # cwd=out_dir below, so any relative --tracePath/--config strings we hand it
    # would otherwise get re-resolved against that new cwd (silently writing the
    # trace output to a wrong nested directory that ends up empty).
    in_dir = os.path.abspath(in_dir)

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

        # Build a temporary config for the post-run invocation. Options are only
        # inserted when provided so the generated config stays minimal.
        other_options = ""
        if powerdraw_memory:
            other_options += f"\npowerdrawMem = {powerdraw_memory}"
        if cpu_power_model:
            other_options += f"\ncpuPowerModel = {cpu_power_model}"
        elif tdp:
            other_options += "\nignoreCpuModel = true"
            other_options += f"\npowerdrawCpuDefault = {tdp}"

        config = default_config.format(
            plugin_id=plugin_id,
            outdir=out_dir,
            timestamp=timestamp,
            other_options=other_options,
        )

        config_path = os.path.join(out_dir, f"post_run_{timestamp}.config")

        with open(config_path, "w") as f:
            f.write(config)

        print(f"Running post-run processing for {in_path} with config {config_path}...")
        post_run_process = Popen(
            [
                "nextflow",
                "plugin",
                "nf-co2footprint:postRun",
                "--tracePath",
                in_path,
                "--config",
                config_path,
                "--delimiter",
                delimiter,
            ],
            cwd=out_dir,
        )
        _stdout, _stderr = post_run_process.communicate()

        # After postRun has written the JSON provenance file, patch its
        # simplified session block using values from the original provenance.
        if post_run_process.returncode != 0:
            raise RuntimeError(
                f"postRun failed for {in_path} (exit {post_run_process.returncode})"
            )
        elif cpu_power_model or powerdraw_memory:
            provenance_base = ".".join(
                in_path.replace("execution_trace_", "co2footprint_data_").split(".")[
                    :-1
                ]
            )
            # Older runs write the original provenance as .yaml; newer plugin
            # versions write it as RO-Crate-style .json.
            for ext in ("yaml", "json"):
                provenance_path = f"{provenance_base}.{ext}"
                if os.path.exists(provenance_path):
                    break
            else:
                # A trace with no matching original provenance means that
                # run's live plugin write never completed; skip it rather
                # than fail the whole batch over one bad replicate.
                print(
                    f"Skipping {in_path}: no original provenance file found at "
                    f"{provenance_base}.(yaml|json)"
                )
                continue
            modify_session(
                provenance_path,
                out_dir,
                cpu_power_model,
                powerdraw_memory,
                tdp,
            )

        # logger.log(f"Post-run processing completed for {in_path}. Output written to {out_dir}.", level="INFO", verbosity=1)
        # logger.log(f"Post-run stdout: {stdout}", level="DEBUG", verbosity=0)
        # logger.log(f"Post-run stderr: {stderr}", level="DEBUG", verbosity=0)


# CLI
argparser = argparse.ArgumentParser(
    "Benchmarking summarizer",
    usage="uv run python -m scripts.calculation.post_run -i out/measurements/<machine>/<version>/<run>/pipelines/<pipeline> -o post_run -c out/measurements/<machine>/machine_config.json",
)
argparser.add_argument("-i", "--in_dir")
argparser.add_argument("-o", "--out_path")
argparser.add_argument("-p", "--target_prefix", default=r"execution_trace_")
argparser.add_argument("-d", "--delimiter", default=",")
argparser.add_argument(
    "-c",
    "--config",
    help="Path to machine_config.json (provides tdp_per_core and cpu_power_model defaults)",
)
argparser.add_argument(
    "-f",
    "--fitted",
    action="store_true",
    help="Use a fitted cpu_power_model_* from --config instead of TDP",
)
argparser.add_argument(
    "--model-key",
    dest="model_key",
    default="cpu_power_model_linear",
    help="Key in machine_config.json to use when --fitted is set (default: cpu_power_model_linear)",
)
argparser.add_argument(
    "-cpu",
    "--cpu_power_model",
    help="Groovy-style CPU power model closure, e.g. '{coreUsage -> coreUsage * 10.0}'",
)
argparser.add_argument(
    "-ts",
    "--ts_dir",
    help="Directory containing ts-{machine}-{1,2,3}.csv turbostress files",
)
argparser.add_argument(
    "-m", "--machine", help="Machine name for turbostress files (e.g. 'ramses')"
)
argparser.add_argument("-mem", "--powerdraw_memory", type=float, default=None)
argparser.add_argument("-tdp", "--tdp", type=float, default=None)
argparser.add_argument(
    "--plugin-id",
    dest="plugin_id",
    default=PLUGIN_ID,
    help=(
        "Plugin id used for the post-run config (default: %(default)s). "
        "Use 'nf-co2footprint@1.4.1' for the 4.9 runs."
    ),
)
argparser.add_argument(
    "--degree",
    type=int,
    default=1,
    help="Polynomial degree for turbostress fit (default: 1 = linear)",
)
argparser.add_argument(
    "--fit-cpu-model",
    metavar="PATH",
    dest="fit_cpu_model",
    help=(
        "Fit cpu_power_model from --ts_dir/--machine and update the machine_config.json at PATH. "
        "Requires --ts_dir and --machine. All other fields in the config are preserved. "
        "Expected machine_config.json structure: "
        '{"tdp_per_core": <W>, "logical_cores": <n>, "memory_gb": <GB>, "cpu_power_model": "<Groovy closure>"}'
    ),
)

if __name__ == "__main__":
    args = argparser.parse_args()

    if args.fit_cpu_model:
        missing = [
            f
            for f, v in [("--ts_dir", args.ts_dir), ("--machine", args.machine)]
            if v is None
        ]
        if missing:
            raise ValueError(f"--fit-cpu-model requires: {', '.join(missing)}")
        config_out = {}
        if os.path.exists(args.fit_cpu_model):
            with open(args.fit_cpu_model) as f:
                config_out = json.load(f)
        config_out.pop("cpu_power_model", None)  # remove old key if present
        config_out.pop("cpu_power_model_quadratic", None)  # no longer supported

        linear_model = fit_cpu_power_model(
            args.ts_dir, args.machine, degree=1, proportional_idle=False
        )
        print(
            f"Fitted linear model (raw, no proportional-idle redistribution): {linear_model}"
        )
        config_out["cpu_power_model_linear"] = linear_model

        with open(args.fit_cpu_model, "w") as f:
            json.dump(config_out, f, indent=4)
            f.write("\n")
        print(f"cpu_power_model_linear updated in {args.fit_cpu_model}")
        raise SystemExit(0)

    machine_config = {}
    if args.config:
        with open(args.config) as f:
            machine_config = json.load(f)

    tdp = args.tdp if args.tdp is not None else machine_config.get("tdp_per_core")
    powerdraw_memory = (
        args.powerdraw_memory
        if args.powerdraw_memory is not None
        else machine_config.get("powerdraw_memory", 0.3725)
    )

    cpu_power_model = args.cpu_power_model
    if not cpu_power_model and args.fitted:
        model_key = args.model_key
        cpu_power_model = machine_config.get(model_key, "")
        if not cpu_power_model:
            raise ValueError(f"--fitted specified but no '{model_key}' found in config")
        print(
            f"Using fitted CPU power model '{model_key}' from config: {cpu_power_model}"
        )
    if args.ts_dir and args.machine:
        cpu_power_model = fit_cpu_power_model(args.ts_dir, args.machine, args.degree)
        print(f"Fitted CPU power model: {cpu_power_model}")

    main(
        args.in_dir,
        args.out_path,
        args.target_prefix,
        args.delimiter,
        cpu_power_model,
        powerdraw_memory,
        tdp,
        args.plugin_id,
    )
