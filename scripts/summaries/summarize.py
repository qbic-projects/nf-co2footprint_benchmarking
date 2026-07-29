import os
import sys
import re
from os.path import join
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any, Callable, List
import numpy as np
import pandas as pd
import yaml
import argparse

from tqdm.auto import tqdm

# Ensure project root is on sys.path for package-relative imports
# (when run as a script, sys.path[0] is the script's directory, not the project root)
_scripts_root = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _scripts_root not in sys.path:
    sys.path.insert(0, _scripts_root)

from scripts.logging.logging import logger


LOCAL_TIMEZONE = ZoneInfo("Europe/Berlin")  # our local timezone


class LenientSafeLoader(yaml.SafeLoader):
    """YAML loader that falls back gracefully for unknown tags."""


def _construct_unknown_tag(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    return None


LenientSafeLoader.add_multi_constructor("", _construct_unknown_tag)


# --- Unit / value helpers ----------------------------------------------------
def to_float(s: str):
    """
    Convert a string to float and return np.nan if not possible.
    """
    try:
        return float(s)
    except ValueError:
        return np.nan


def scale_units(
    value: float | str, scale: str | None, unit: str, targetScale: str
) -> float:
    """
    Scale a quantity along a scale with a unit. Only returns the numeric value.

    :param value: The numeric value.
    :type value: float | str
    :param scale: The scale of the quantity.
    :type scale: str | None
    :param unit: The unit string that is to be converted.
    :type unit: str
    :param targetScale: The target scale that is to be converted to.
    :type targetScale: str
    :return: The numberic value of a scaled quantity.
    :rtype: float
    """
    if isinstance(value, str):
        split = value.split(" ")
        value = float(split[0])
        if unit is None:
            unit = split[1][1:]
        if scale is None:
            scale = split[1].removesuffix(unit)

    if scale is None:
        raise Exception(
            "Must give a String argument for value, if no scale is known. Passing the unit is also helpful."
        )

    scalingFactor = 1000

    scales = ["p", "n", "u", "m", "", "k", "M", "G", "T", "P", "E"]

    scaleIndex = scales.index(scale)
    targetScaleIndex = scales.index(targetScale)

    difference = targetScaleIndex - scaleIndex

    return value / scalingFactor**difference


def scale_time(value: float, unit: str = "ms", targetUnit: str = "s") -> float:
    """
    Scale a time value to a target time Unit.

    :param value: Numeric value.
    :type value: float
    :param unit: The current unit of time (default: "ms").
    :type unit: str
    :param targetUnit: The targeted unit of time (default: "s")
    :type targetUnit: str
    :return: The numeric value after the conversion.
    :rtype: float
    """
    units = ["ns", "mus", "ms", "s", "min", "h", "days", "weeks", "months", "years"]
    steps = [1000.0, 1000.0, 1000.0, 60.0, 60.0, 24.0, 7.0, 4.35, 12.0]

    start = units.index(unit)
    target = units.index(targetUnit)

    if target > start:
        for step in steps[start:target]:
            value /= step
    elif target < start:
        for step in steps[target:start]:
            value *= step

    return value


def match_value(string: str) -> float:
    """
    Extract the leading numeric value from a string and convert it to float.

    Handles numbers with optional decimal point and scientific notation,
    e.g. "12.3 kWh" or "4.5e-3 g".

    Examples:
        >>> match_value("12.3 kWh")
        12.3
        >>> match_value("4.5e-3 g")
        0.0045
        >>> match_value("42 W")
        42.0
    """
    matches = re.match(r"^(\d+\.?\d*e?-?\+?\d*)", string)
    assert matches
    return float(matches[0])


def select_from_list(array: list, selector, modifier=lambda x: x) -> list:
    return [modifier(element) for element in array if selector(element)]


# --- Collection / dataframe helpers -----------------------------------------
def save_clean_df(df: pd.DataFrame, save_path: str, sorting_value: str) -> pd.DataFrame:
    if df is not None and not df.empty:
        df = df.sort_values(sorting_value)
        df = df.reset_index(drop=True)

        # save combined summary as TSV
        df.to_csv(save_path, sep="\t", index=False)

    return df


def list_get_default(arr: List[Any] | np.ndarray[Any], i: int, default: Any) -> Any:
    if i < len(arr):
        return arr[i]
    else:
        return default


def check_num_runs(found_path_lists: dict[str, list[str]]):
    num_runs = {label: len(path_list) for label, path_list in found_path_lists.items()}
    assert len(set(num_runs.values())) == 1, (
        f"Not all runs have equal length: {num_runs}"
    )


def add_filled(d: dict, label: str, arr: list):
    if arr:
        d[label] = arr
    return d


def is_background_wattmeter_file(filename: str) -> bool:
    """
    Match wattmeter background filenames.
    """
    return filename.startswith("wattmeter_") and filename.endswith(".tsv")


def is_background_rapl_file(filename: str) -> bool:
    """
    Match RAPL background filenames.
    """
    return filename.startswith("rapl_") and filename.endswith(".txt")


def parse_rapl_timestamp(path: str) -> datetime:
    """
    Parse timestamps from both pipeline and background RAPL filenames.
    Supports:
    - rapl_energy_<timestamp>.txt
    - rapl_<timestamp>.txt
    """
    filename = os.path.basename(path).removesuffix(".txt")
    for prefix in ("rapl_energy_", "rapl_"):
        if filename.startswith(prefix):
            return datetime.strptime(
                filename.removeprefix(prefix),
                "%Y-%m-%d_%H-%M-%S",
            )

    raise ValueError(
        f"Could not parse RAPL timestamp from filename '{os.path.basename(path)}'"
    )


# --- Background / baseline helpers ------------------------------------------
def determine_baseline(
    background_dir: str,
    baseline_name: str,
    summary_method: Callable,
    selection_method: Callable,
    suffix: str = "",
) -> float:
    dir_path = join(background_dir, baseline_name)
    assert os.path.isdir(dir_path), (
        f"No directory with background measurements found at {dir_path}"
    )
    files = [join(dir_path, f) for f in os.listdir(dir_path) if selection_method(f)]

    if files:
        # summarize each baseline (background) run and append to background_runs_df
        avg_powers = np.array(
            [summary_method(file).get(f"avg_power{suffix}[W]") for file in files]
        ).flatten()  # type: ignore
        np.nan_to_num(avg_powers)

        # average background power used as baseline
        return avg_powers.mean()
    else:
        return 0.0


def time_specific_usage(
    df: pd.DataFrame,
    value_cols: list[str],
    start_col: str = "start",
    end_col: str = "complete",
) -> pd.DataFrame:
    """
    Calculated the total value over time and the total time over a timeseries of tasks.

    :param df: Dataframe with data.
    :type df: pd.DataFrame
    :param value_cols: Columns with value for usage calculation.
    :type value_cols: list[str]
    :param start_col: Column with start timepoints.
    :type start_col: str
    :param end_col: Column with end timepoints.
    :type end_col: str
    :return: The cumulative time series of used resources.
    :rtype: pandas.Dataframe
    """
    # Build start/end events (Subtracts the value from the cumulative total, when the event ends)
    start_df = df[[start_col, *value_cols]].rename(columns={start_col: "time"})
    end_df = df[[*value_cols]] * -1
    end_df["time"] = df[end_col]
    events = pd.concat([start_df, end_df])

    # Sort events by time
    events = events.sort_values("time")

    # Cumulative CPU usage after each event
    for value_col in value_cols:
        events[f"{value_col}_in_use"] = events[value_col].cumsum()

    # Time deltas to next event
    events["dt"] = events["time"].shift(-1) - events["time"]

    # Drop last row (no duration)
    events = events.dropna(subset=["dt"])

    return events


# --- Timestamp / path helpers ------------------------------------------------
def get_wattmeter_pipeline_name(path: str) -> str:
    """
    Extract the pipeline name from a wattmeter measurement path.
    """
    parts = os.path.normpath(path).split(os.sep)
    if "pipelines" in parts:
        pipeline_idx = parts.index("pipelines") + 1
        if pipeline_idx < len(parts):
            return parts[pipeline_idx]

    filename = os.path.basename(path).removesuffix(".tsv")
    if filename.startswith("wattmeter_"):
        return filename.removeprefix("wattmeter_").rsplit("_", 2)[0]

    return filename.split("_")[0]


def to_local_timestamp(timestamp: str) -> pd.Timestamp:
    """
    Convert a timestamp string to Europe/Berlin local time.
    If the input is timezone-aware, convert it properly.
    If it is naive, interpret it as already local time.
    """
    ts = pd.to_datetime(timestamp)
    if ts.tzinfo is not None:
        return ts.tz_convert(LOCAL_TIMEZONE).tz_localize(None).round("s")
    return ts.round("s")


# --- Single-file summary methods --------------------------------------------
def summarize_wattmeter(
    path: str, run_name: str = "", machine: str = "", background_W: float = 0.0
) -> pd.DataFrame:
    """
    Summarize one measurement TSV by computing runtime and energy statistics.

    Parameters
    ----------
    path : str
        Path to the measurement file.
    background_W : float, optional
        Baseline power (W) to subtract from each reading.

    Returns
    -------
    pd.DataFrame
        One-row DataFrame with runtime, energy consumption, and averages.
    """
    df = pd.read_csv(path, sep="\t")

    # Convert power to W and subtract baseline
    df["power_W"] = df["power_mW"] / 1000
    df["energy_consumption[W]"] = df["power_W"] - background_W

    summary = {
        "observation_method": "Watt-Meter",
        "run": run_name,
        "machine": machine,
        "pipeline": get_wattmeter_pipeline_name(path),
        "timestamp": to_local_timestamp(df["timestamp"][0]),
        "runtime[s]": 0,
        "energy_consumption[Wh]": df["energy_consumption[W]"].sum()
        / (60 * 60 * 2),  # Conversion  Wh
        "start": to_local_timestamp(df["timestamp"][0]),
        "end": to_local_timestamp(df["timestamp"][len(df) - 1]),
        "runtime": 0,
        "total_energy_consumption[Wh]": df["power_W"].sum()
        / (
            60 * 60 * 2
        ),  # Measurement interval: 0.5s -> Watt value counts half towards 1 Ws <- 60 in 1 Wmin <- 60 in 1 Wh
        "avg_power[W]": df["energy_consumption[W]"].mean(),
        "avg_total_power[W]": df["power_W"].mean(),
        "avg_current[A]": df["current_mA"].mean() / 1000,
        "avg_voltage[V]": df["voltage_V"].mean(),
        "path": path,
    }

    # Calculate runtime from localized start/end timestamps.
    summary["runtime[s]"] = (summary["end"] - summary["start"]).total_seconds()

    return pd.DataFrame({k: [v] for k, v in summary.items()})


def summarize_co2trace(
    path: str, run_name: str, machine: str, pipeline: str | None = None
) -> pd.DataFrame:
    """
    Summarize a single nf-co2footprint plugin trace file into one aggregated row.

    The function reads a tab-separated plugin trace file and computes
    overall runtime, total energy consumption (in Wh), and total CO₂e
    emissions (in g). It also extracts machine and pipeline information
    from the directory structure and parses the timestamp from the file name.

    Args:
        path (str): Full path to a nf-co2footprint plugin trace file
            (e.g. ".../<machine>/<pipeline>/co2trace_2025-09-22_12-15-00.txt").
        machine (str):
    Returns:
        pd.DataFrame: A one-row DataFrame with the following columns:
            - type: constant string "plugin"
            - machine: name of the machine (taken from parent folder)
            - pipeline: name of the pipeline run (taken from folder name)
            - timestamp: timestamp (rounded to the nearest minute)
            - runtime[s]: total runtime in seconds
            - energy_consumption[Wh]: total energy consumption in watt-hours
            - total_energy_consumption[Wh]: same raw total energy value; no
              hardware background subtraction is applied to plugin estimates
            - CO2e[g]: total CO₂-equivalent emissions in grams
            - powerdraw_cpu[W]: CPU power draw in watts (from first row)
    """
    df = pd.read_csv(path, sep="\t")

    # Extract pipeline run name and machine name from the file path
    name = pipeline if pipeline is not None else os.path.split(os.path.dirname(path))[1]

    # Extract and parse timestamp from the file name (after the 2nd underscore)
    timestamp = datetime.strptime(
        "_".join(os.path.basename(path).removesuffix(".txt").split("_")[2:]),
        "%Y-%m-%d_%H-%M-%S",
    )

    # Initialize summary dictionary with default values
    summary = {
        "observation_method": "nf-co2footprint (linear TDP)",
        "run": run_name,
        "machine": machine,
        "pipeline": name,
        "timestamp": pd.to_datetime(timestamp),
        "runtime[s]": 0.0,
        "energy_consumption CPU[Wh]": 0.0,
        "energy_consumption memory[Wh]": 0.0,
        "energy_consumption[Wh]": 0.0,
        "CO2e[g]": 0.0,
    }

    # Store the CPU power draw (take the numeric part of the first row's "powerdraw_cpu" column)
    summary["powerdraw_cpu[W]"] = float(df["powerdraw_cpu"][0].split(" ")[0])

    # Loop over each process/task row to sum up energy, CO2e and runtime
    for i, row in df.iterrows():
        # Convert energy consumption to Wh and add to total
        energy = scale_units(row["energy_consumption"], None, "Wh", "")
        energy_consumption_memory = scale_units(
            row["raw_energy_memory"], None, "Wh", ""
        )
        energy_consumption_cpu = scale_units(
            row["raw_energy_processor"], None, "Wh", ""
        )

        summary["energy_consumption[Wh]"] += energy
        summary["energy_consumption CPU[Wh]"] += energy_consumption_cpu
        summary["energy_consumption memory[Wh]"] += energy_consumption_memory

        # Convert CO2e emissions to grams and add to total
        co2 = scale_units(row["CO2e"], None, "g", "")
        summary["CO2e[g]"] += co2

        # Parse and convert process runtime (e.g. "2 m 5 s") to seconds
        time = 0.0
        for t in row["realtime"].split(" "):
            m = re.match(r"^(\d*)", t)
            if m:
                v = float(m[0])
                time += scale_time(v, t.removeprefix(m[0]), targetUnit="s")
        summary["runtime[s]"] += time

    summary["total_energy_consumption[Wh]"] = summary["energy_consumption[Wh]"]

    # Wrap each value in a list so that pd.DataFrame creates a single-row DataFrame
    summary = {key: [value] for key, value in summary.items()}

    return pd.DataFrame(summary)


def _normalize_ro_crate_session(info: dict) -> dict:
    """
    Adapt the RO-Crate-style live-session JSON (no top-level ``values``/``session``
    key; the session fields sit directly on ``info``, each shaped as
    ``{"value": ..., "unitText": ..., "additionalProperty": {"readable": ...}}``)
    into the ``{"raw": {"value", "unit"}, "readable": ...}`` shape the rest of
    this function expects, so it can be treated just like the older formats.

    A few fields were renamed going from the old camelCase session schema to
    the new snake_case RO-Crate one (e.g. ``energy`` -> ``energy_consumption``);
    those are mapped back to their old names here. ``duration``/``realtime``
    and ``submit``/``start``/``complete`` are encoded as ISO 8601 duration/
    datetime strings (schema:Duration / schema:DateTime) rather than raw
    millisecond numbers, so they need parsing instead of a straight passthrough.
    """
    rename_to_old = {
        "energy_consumption": "energy",
        "raw_energy_processor": "rawEnergyProcessor",
        "raw_energy_memory": "rawEnergyMemory",
        "CO2e": "co2e",
        "%cpu": "cpuUsage",
        "carbon_intensity": "ci",
        "powerdraw_cpu": "powerdrawCPU",
    }
    skip_keys = {"@context", "@id", "@type", "workflowLevel", "hasPart"}

    values = {}
    for key, entry in info.items():
        if key in skip_keys or not isinstance(entry, dict) or "value" not in entry:
            continue

        value = entry["value"]
        unit = entry.get("unitText", "")
        schema_type = entry.get("@type")
        if schema_type == "schema:Duration":
            value = pd.Timedelta(value).total_seconds() * 1000
            unit = "ms"
        elif schema_type == "schema:DateTime":
            value = pd.to_datetime(value).value / 1e6
            unit = "ms"

        out_key = rename_to_old.get(key, key)
        values[out_key] = {
            "raw": {"value": value, "unit": unit},
            "readable": entry.get("additionalProperty", {}).get("readable"),
        }
    return values


def summarize_co2session(
    path: str, run_name: str, machine: str, pipeline: str | None = None
) -> pd.DataFrame:
    """
    Summarize a single nf-co2footprint session file into one aggregated row.

    Handles the YAML format produced during live pipeline runs
    (``co2footprint_data_<timestamp>.yaml``, data under ``values`` key), the
    JSON provenance format produced by postRun (``co2footprint_data_<timestamp>.json``,
    data under ``session`` key), and the newer RO-Crate-style live-session JSON
    (data on the top-level object itself, see ``_normalize_ro_crate_session``).
    """
    with open(path, "r") as in_file:
        info = yaml.load(in_file, Loader=LenientSafeLoader)

    if "values" in info:
        values = info["values"]
    elif "session" in info:
        values = info["session"]
    else:
        values = _normalize_ro_crate_session(info)
    if pipeline is None:
        pipeline = os.path.split(os.path.dirname(path))[1]
    ts = _extract_file_timestamp(path)
    if ts is not None:
        timestamp = ts
    else:
        timestamp = datetime.strptime(
            "_".join(
                os.path.basename(path)
                .removesuffix(".yaml")
                .removesuffix(".json")
                .split("_")[2:]
            ),
            "%Y-%m-%d_%H-%M-%S",
        )
    time_units = {
        "ns",
        "mus",
        "ms",
        "s",
        "min",
        "h",
        "days",
        "weeks",
        "months",
        "years",
    }

    def raw_value(key: str, default=None):
        entry = values.get(key)
        if entry is None:
            return default
        return entry.get("raw", {}).get("value", default)

    def scaled_raw_value(
        key: str, target_unit: str, target_scale: str = "", default=0.0
    ) -> float:
        entry = values.get(key)
        if entry is None:
            return default

        raw = entry.get("raw", {})
        value = raw.get("value", default)
        unit = raw.get("unit", target_unit)
        scale = raw.get("scale", "")

        return scale_units(float(value), scale, unit, target_scale)

    def as_seconds(key: str, default=0.0) -> float:
        entry = values.get(key)
        if entry is None:
            return default

        raw = entry.get("raw", {})
        value = raw.get("value", default)
        unit = raw.get("unit", "ms")

        return scale_time(float(value), unit=unit, targetUnit="s")

    def as_wh(key: str, default=0.0) -> float:
        return scaled_raw_value(key, "Wh", default=default)

    def as_gb(key: str, default=0.0) -> float:
        return scaled_raw_value(key, "B", "G", default=default)

    def normalized_session_field(key: str) -> tuple[str, Any]:
        entry = values.get(key, {})
        raw = entry.get("raw", {})
        value = raw.get("value")
        unit = raw.get("unit")
        scale = raw.get("scale", "")

        field_map = {
            "status": ("status", lambda: value),
            "duration": ("duration[s]", lambda: as_seconds("duration")),
            "realtime": ("runtime[s]", lambda: as_seconds("realtime")),
            "energy": ("energy_consumption[Wh]", lambda: as_wh("energy")),
            "rawEnergyProcessor": (
                "energy_consumption CPU[Wh]",
                lambda: as_wh("rawEnergyProcessor"),
            ),
            "rawEnergyMemory": (
                "energy_consumption memory[Wh]",
                lambda: as_wh("rawEnergyMemory"),
            ),
            "co2e": ("CO2e[g]", lambda: scaled_raw_value("co2e", "g")),
            "cpuUsage": ("cpu_usage[%]", lambda: float(raw_value("cpuUsage", 0.0))),
            "memory": ("memory[GB]", lambda: as_gb("memory")),
            "peak_rss": ("peak_rss[GB]", lambda: as_gb("peak_rss")),
            "peak_vmem": ("peak_vmem[GB]", lambda: as_gb("peak_vmem")),
            "read_bytes": ("read[GB]", lambda: as_gb("read_bytes")),
            "write_bytes": ("write[GB]", lambda: as_gb("write_bytes")),
            "ci": ("carbon_intensity[gCO2e/kWh]", lambda: float(raw_value("ci", 0.0))),
            "powerdrawCPU": (
                "powerdraw_cpu[W]",
                lambda: float(raw_value("powerdrawCPU", 0.0)),
            ),
            "cpus": ("cpus", lambda: float(raw_value("cpus", 0.0))),
        }

        if key in field_map:
            name, getter = field_map[key]
            return name, getter()

        if isinstance(value, str):
            return key, value

        if unit in time_units:
            return f"{key}[s]", scale_time(float(value), unit=unit, targetUnit="s")

        if unit == "B":
            return f"{key}[GB]", scale_units(float(value), scale, unit, "G")

        if unit == "Wh":
            return f"{key}[Wh]", scale_units(float(value), scale, unit, "")

        if unit == "g":
            return f"{key}[g]", scale_units(float(value), scale, unit, "")

        if unit == "W":
            return f"{key}[W]", scale_units(float(value), scale, unit, "")

        if value is None:
            return key, None

        return key, float(value) if isinstance(value, (int, float)) else value

    summary = {
        "observation_method": "nf-co2footprint (session)",
        "run": run_name,
        "machine": machine,
        "pipeline": pipeline,
        "timestamp": pd.to_datetime(timestamp),
    }

    for key in values:
        column_name, normalized_value = normalized_session_field(key)
        summary[column_name] = normalized_value

    return pd.DataFrame({k: [v] for k, v in summary.items()})


def summarize_ichnos(
    path: str, run_name: str, machine: str, pipeline: str
) -> pd.DataFrame:
    """
    Summarize an IchnosCF (OperationalCarbon) YAML-based summary file.

    The function parses energy consumption and carbon emissions
    (operational and embodied), converts energy values from kWh to Wh,
    and returns a one-row pandas DataFrame.

    Args:
        path (str): Full path to an Ichnos summary file, e.g.
            ".../ichnos_2025-09-22_12-15-00-summary.txt".
        machine (str): Machine name (must be provided explicitly).
        pipeline (str): Pipeline/run name (must be provided explicitly).
    Returns:
        pd.DataFrame: A single-row DataFrame with columns:
            - type: "ichnos"
            - machine: machine name
            - pipeline: pipeline/run name
            - timestamp: datetime of the run
            - power_model: power model used (linear / baseline / minmax)
            - energy_consumption[Wh]: total energy consumption incl. PUE (Wh)
            - total_energy_consumption[Wh]: same raw total energy value; no
              hardware background subtraction is applied to Ichnos estimates
            - CO2e[g]: operational carbon emissions (g)
            - embodied_CO2e[g]: embodied carbon emissions (g)
    """
    # Parse timestamp from file name (last two underscore-separated parts)
    timestamp = datetime.strptime(
        "_".join(os.path.basename(path).removesuffix("-summary.txt").split("_")[-2:]),
        "%Y-%m-%d_%H-%M-%S",
    )

    # Read YAML content of the Ichnos summary file
    with open(path, "r") as in_file:
        info = yaml.safe_load(in_file)

    # Flatten nested YAML structure into a single dictionary
    raw = {}
    for arr in info.values():
        for entry in arr:
            raw.update(entry)

    # Total energy consumption in Wh (CPU + memory energy, including PUE)
    energy_consumption_cpu = match_value(raw["Energy Consumption (inc. PUE)"]) * 10**3
    energy_consumption_memory = (
        match_value(raw["Task Memory Energy Consumption (inc. PUE)"]) * 10**3
    )
    energy_consumption = energy_consumption_cpu + energy_consumption_memory

    # Power model name (take last underscore-separated part)
    raw_pm = raw.get("power model selected", None)
    power_model = raw_pm.split("_")[-1] if isinstance(raw_pm, str) else None

    # Build summary DataFrame
    summary = {
        "observation_method": f"Ichnos ({power_model} fit)",
        "run": run_name,
        "machine": machine,
        "pipeline": pipeline,
        "timestamp": timestamp,
        "power_model": power_model,
        "energy_consumption CPU[Wh]": energy_consumption_cpu,
        "energy_consumption memory[Wh]": energy_consumption_memory,
        "energy_consumption[Wh]": energy_consumption,
        "total_energy_consumption[Wh]": energy_consumption,
        "CO2e[g]": match_value(raw["Operational Carbon Emissions"]),
        "embodied_CO2e[g]": match_value(raw["Embodied Carbon Emissions"]),
    }

    return pd.DataFrame({k: [v] for k, v in summary.items()})


def summarize_perf(
    path: str,
    run_name: str = "",
    machine: str = "",
    pipeline: str = "",
    background_W: float = 0.0,
    background_cores_W: float = 0.0,
    background_ram_W: float = 0.0,
) -> pd.DataFrame:
    """
    Summarize a perf output file

    The function parses energy consumption from perf output,
    and returns a one-row pandas DataFrame.

    Args:
        path (str): Full path to a perf file
        machine (str): Machine name (must be provided explicitly).
        pipeline (str): Pipeline/run name (must be provided explicitly).

    Returns:
        pd.DataFrame: A single-row DataFrame with columns:
            - observation_method: "RAPL (perf stats)"
            - machine: machine name
            - pipeline: pipeline/run name
            - timestamp: datetime of the run
            - runtime[s]: total runtime in seconds
            - avg_power[W]: average power consumption in W
            - energy_consumption[Wh]: total energy consumption (Wh)
            - total_energy_consumption[Wh]: total energy consumption without background subtraction (Wh)
    """
    # Extract and parse timestamp from the file name
    timestamp = parse_rapl_timestamp(path)

    runtime_line = None
    energy_line = None
    energy_line_cpu = None
    energy_line_memory = None
    with open(path, "r") as perf_file:
        while not (energy_line and runtime_line):
            line = perf_file.readline()
            if "power/energy-pkg/" in line:
                energy_line = line
            if "power/energy-ram/" in line:
                energy_line_memory = line
            if "power/energy-cores/" in line:
                energy_line_cpu = line
            elif "seconds time elapsed" in line:
                runtime_line = line

    runtime = float(runtime_line.replace("seconds time elapsed", "").strip())
    energy_str = energy_line.strip().split(" ")[0].replace(",", "")
    energy_consumption = to_float(energy_str)
    summary = {
        "observation_method": "RAPL (perf stats)",
        "run": run_name,
        "machine": machine,
        "pipeline": pipeline,
        "timestamp": timestamp,
        "runtime[s]": runtime,
        "avg_power[W]": energy_consumption / runtime,
        "energy_consumption[Wh]": (energy_consumption - (background_W * runtime))
        / 3600.0,
        "total_energy_consumption[Wh]": energy_consumption
        / 3600.0,  # divide by 3600 to convert from J to Wh
    }

    if energy_line_cpu:
        energy_str_cpu = energy_line_cpu.strip().split(" ")[0].replace(",", "")
        energy_consumption_cpu = to_float(energy_str_cpu)
        summary["energy_consumption cores[Wh]"] = (
            energy_consumption_cpu - (background_cores_W * runtime)
        ) / 3600.0
        summary["total_energy_consumption cores[Wh]"] = energy_consumption_cpu / 3600.0
        summary["avg_power_cores[W]"] = energy_consumption_cpu / runtime
    else:
        summary["energy_consumption cores[Wh]"] = np.nan
        summary["total_energy_consumption cores[Wh]"] = np.nan
        summary["avg_power_cores[W]"] = np.nan

    if energy_line_memory:
        energy_str_memory = energy_line_memory.strip().split(" ")[0].replace(",", "")
        energy_consumption_memory = to_float(energy_str_memory)
        summary["energy_consumption memory[Wh]"] = (
            energy_consumption_memory - (background_ram_W * runtime)
        ) / 3600.0
        summary["total_energy_consumption memory[Wh]"] = (
            energy_consumption_memory / 3600.0
        )
        summary["avg_power_memory[W]"] = energy_consumption_memory / runtime
    else:
        summary["energy_consumption memory[Wh]"] = np.nan
        summary["total_energy_consumption memory[Wh]"] = np.nan
        summary["avg_power_memory[W]"] = np.nan

    return pd.DataFrame({k: [v] for k, v in summary.items()})


def summarize_turbostat(
    path: str,
    run_name: str = "",
    machine: str = "",
    pipeline: str = "",
    background_W: float = 0.0,
    runtime_single_measurement: float = 0.5,
) -> pd.DataFrame:
    """
    Summarize a turbostat output file

    The function parses energy consumption from turbostat output
    and returns a one-row pandas DataFrame.

    Args:
        path (str): Full path to a perf file
        machine (str): Machine name (must be provided explicitly).
        pipeline (str): Pipeline/run name (must be provided explicitly).
        background_W (float): The average background Wattage.
        runtime_single_measurement (float): The runtime of a single measurement in seconds (default: 0.5).

    Returns:
        pd.DataFrame: A single-row DataFrame with columns:
            - observation_method: "RAPL (turbostat)"
            - machine: machine name
            - pipeline: pipeline/run name
            - timestamp: datetime of the run
            - runtime[s]: total runtime in seconds
            - avg_power[W]: average power consumption in W
            - energy_consumption[Wh]: total energy consumption (Wh)
            - total_energy_consumption[Wh]: total energy consumption without background subtraction (Wh)
    """
    # Extract and parse timestamp from the file name
    timestamp = parse_rapl_timestamp(path)

    summary = {
        "observation_method": "RAPL (turbostat)",
        "run": run_name,
        "machine": machine,
        "pipeline": pipeline,
        "timestamp": timestamp,
        "runtime[s]": 0.0,
        "energy_consumption[Wh]": 0.0,
        "total_energy_consumption[Wh]": 0.0,  # divide by 3600 to convert from J to Wh
    }

    power_measurements = []
    with open(path, "r") as turbostat_file:
        # Skip first line
        for line in turbostat_file.readlines()[1::2]:
            power = float(line.strip())
            power_measurements.append(power)
            summary["runtime[s]"] += runtime_single_measurement
            summary["energy_consumption[Wh]"] += (
                runtime_single_measurement * (power - background_W)
            ) / 3600.0
            summary["total_energy_consumption[Wh]"] += (
                runtime_single_measurement * power
            ) / 3600.0

    power_measurements = np.array(power_measurements)
    summary["avg_power[W]"] = power_measurements.mean()

    return pd.DataFrame({k: [v] for k, v in summary.items()})


def summarize_rapl(
    path: str,
    run_name: str = "",
    machine: str = "",
    pipeline: str = "",
    background_W: float = 0.0,
    background_cores_W: float = 0.0,
    background_ram_W: float = 0.0,
    runtime_single_measurement: float = 0.5,
) -> pd.DataFrame:
    """
    Wrapper method for summary of turbostat or perf readings.

    :param path: Description
    :type path: str
    :param machine: Description
    :type machine: str
    :param pipeline: Description
    :type pipeline: str
    :param background_W: Description
    :type background_W: float
    :param runtime_single_measurement: Description
    :type runtime_single_measurement: float
    :return: Description
    :rtype: DataFrame
    """
    with open(path, "r") as rapl_file:
        first_line = rapl_file.readline()

    if first_line.strip() == "PkgWatt":
        return summarize_turbostat(
            path, run_name, machine, pipeline, background_W, runtime_single_measurement
        )
    else:
        return summarize_perf(
            path,
            run_name,
            machine,
            pipeline,
            background_W,
            background_cores_W,
            background_ram_W,
        )


def summarize_execution_trace(
    path: str, run_name: str = "", machine: str = "", pipeline: str = ""
) -> pd.DataFrame:
    """
    Summarize execution traces.

    :param path: Description
    :type path: str
    :param machine: Description
    :type machine: str
    :param pipeline: Description
    :type pipeline: str
    :return: Description
    :rtype: DataFrame
    """
    # Extract and parse timestamp from the file name
    timestamp = datetime.strptime(
        os.path.basename(path).removeprefix("execution_trace_").removesuffix(".txt"),
        "%Y-%m-%d_%H-%M-%S",
    )
    df = pd.read_csv(path)

    summary = {
        "run": run_name,
        "machine": machine,
        "pipeline": pipeline,
        "timestamp": timestamp,
        "runtime[s]": df["realtime"].sum() / 1000,
        "duration[s]": df["duration"].sum() / 1000,
        "read[GB]": df["read_bytes"].sum() / 10**9,
        "write[GB]": df["write_bytes"].sum() / 10**9,
    }
    summary["misc_time[s]"] = summary["duration[s]"] - summary["runtime[s]"]

    # CPU-time / memory-time: total resource work done by the pipeline.
    # realtime is in milliseconds; ms_to_h converts to hours.
    ms_to_h = 1 / 1000 / 3600
    summary["cpu_time[CPUh]"] = float((df["cpus"] * df["realtime"]).sum() * ms_to_h)
    summary["cpu_usage_time[CPUh]"] = float(
        (df[r"%cpu"] / 100 * df["realtime"]).sum() * ms_to_h
    )
    summary["mem_time[GBh]"] = float(
        (df["memory"] * df["realtime"]).sum() * ms_to_h / 10**9
    )
    summary["peak_rss_time[GBh]"] = float(
        (df["peak_rss"] * df["realtime"]).sum() * ms_to_h / 10**9
    )

    # Concurrent time-weighted mean: cumulative sum of resources in use simultaneously,
    # weighted by the duration of each concurrency level. Reflects machine parallelism.
    df[r"%cpu"] = df[r"%cpu"] / 100
    time_specific_values = time_specific_usage(
        df, [r"%cpu", "cpus", "memory", "peak_rss"]
    )
    total_time = time_specific_values["dt"].sum()
    # True wall-clock span of the run (first task start to last task complete). Distinct
    # from "runtime[s]" above, which sums every task's own realtime and is therefore
    # inflated by however much concurrency the run had — not a substitute for wall-clock time.
    summary["wall_clock_runtime[s]"] = total_time / 1000
    summary["cpus_concurrent"] = (
        time_specific_values["cpus_in_use"] * time_specific_values["dt"]
    ).sum() / total_time
    summary["cpu_usage_concurrent[CPUs]"] = (
        time_specific_values[r"%cpu_in_use"] * time_specific_values["dt"]
    ).sum() / total_time
    summary["memory_concurrent[GB]"] = (
        (time_specific_values["memory_in_use"] * time_specific_values["dt"]).sum()
        / total_time
    ) / 10**9
    summary["peak_rss_concurrent[GB]"] = (
        (time_specific_values["peak_rss_in_use"] * time_specific_values["dt"]).sum()
        / total_time
    ) / 10**9

    return pd.DataFrame({k: [v] for k, v in summary.items()})


# --- Run / folder / version aggregation -------------------------------------
# --- Parallel run helpers ----------------------------------------------------


def _extract_file_timestamp(path: str) -> datetime | None:
    """Extract a datetime from a filename matching ``YYYY-MM-DD_HH-MM-SS``."""
    base = os.path.basename(path)
    match = re.search(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}", base)
    if match:
        return datetime.strptime(match.group(), "%Y-%m-%d_%H-%M-%S")
    return None


def _detect_parallel_batches(
    paths: list[str], threshold_s: float = 1.0
) -> list[list[str]]:
    """
    Group file paths into parallel batches based on timestamp proximity.

    Files whose extracted timestamps differ by at most *threshold_s* seconds
    are placed in the same batch.  A gap larger than *threshold_s* starts a
    new batch.
    """
    if len(paths) <= 1:
        return [paths]

    ts_pairs = [(p, _extract_file_timestamp(p)) for p in paths]
    ts_pairs = [(p, ts) for p, ts in ts_pairs if ts is not None]

    if len(ts_pairs) <= 1:
        return [paths]

    ts_pairs.sort(key=lambda x: x[1])

    batches: list[list[str]] = [[ts_pairs[0][0]]]
    for i in range(1, len(ts_pairs)):
        gap = (ts_pairs[i][1] - ts_pairs[i - 1][1]).total_seconds()
        if gap <= threshold_s:
            batches[-1].append(ts_pairs[i][0])
        else:
            batches.append([ts_pairs[i][0]])
    return batches


def _aggregate_batch_rows(dfs: list[pd.DataFrame], how: str) -> pd.DataFrame:
    """
    Aggregate a list of one-row DataFrames from concurrent instances into a
    single representative row.

    Parameters
    ----------
    dfs : list[pd.DataFrame]
        One-row DataFrames produced by a summariz* function.
    how : {"mean", "sum"}
        * ``"mean"`` – average numeric columns (for wattmeter / RAPL).
        * ``"sum"``   – sum numeric columns (for plugin, Ichnos, sessions, …).

    ``runtime[s]`` is always reduced with *max*, regardless of *how*.
    """
    if not dfs:
        return pd.DataFrame()

    base = dfs[0].copy()

    if len(dfs) > 1:
        numeric_cols = base.select_dtypes(include=[np.number]).columns

        for col in numeric_cols:
            vals = [df[col].iloc[0] for df in dfs]
            if col in ("runtime[s]", "peak_rss[GB]", "peak_vmem[GB]"):
                base[col] = max(vals)
            elif how == "mean":
                base[col] = np.mean(vals)
            else:
                base[col] = np.sum(vals)

    base["num_parallel"] = len(dfs)

    return base


def _is_parallel_run(run_name: str) -> bool:
    """Return True when *run_name* indicates a parallel-execution run."""
    return "parallel" in run_name.lower()


def summarize_run_summary_tables(
    run_path: str,
    machine: str,
    background_name: str | None = None,
    ichnos_models: list[str] = ["ichnos_baseline", "ichnos_linear", "ichnos_minmax"],
    ignored_pipelines: list[str] = [],
) -> tuple[str, dict[str, pd.DataFrame]]:
    """
    Build all summary tables for a benchmarking run.

    :param run_path: Path to the benchmarking run.
    :type run_path: str
    :param machine: Machine name of the run.
    :type machine: str
    :param background_name: Name of the background run (default: None).
    :type background_name: str | None
    :param ichnos_models: Which models of Ichnos should be determined (default: ["ichnos_baseline", "ichnos_linear", "ichnos_minmax"]).
    :type ichnos_models: list[str]
    :param ignored_pipelines: Pipelines that are to be ignored during summary (default: ["idle", "login"]).
    :type ignored_pipelines: list[str]
    :return: The path to the summary directory & a dictionary with all dataframes that were created.
    :rtype: tuple[str, dict[str, DataFrame]]
    """
    run_name = os.path.basename(run_path)

    # --- 1. Determine baseline power for this machine -----------------
    background_path = join(run_path, "background")
    if background_name is None:
        background_name = os.listdir(background_path)[0]

    background_W = determine_baseline(
        background_path,
        background_name,
        summarize_wattmeter,
        is_background_wattmeter_file,
    )
    background_rapl_W = determine_baseline(
        background_path,
        background_name,
        summarize_rapl,
        is_background_rapl_file,
    )

    background_rapl_cores_W = determine_baseline(
        background_path,
        background_name,
        summarize_rapl,
        is_background_rapl_file,
        "_cores",
    )

    background_rapl_ram_W = determine_baseline(
        background_path,
        background_name,
        summarize_rapl,
        is_background_rapl_file,
        "_memory",
    )

    # --- 2. Summarize all pipeline runs for this machine ----------
    pipelines_path = join(run_path, "pipelines")
    pipelines = select_from_list(
        os.listdir(pipelines_path),
        lambda x: x not in ignored_pipelines and os.path.isdir(join(pipelines_path, x)),
    )

    # summarize each run and append to the overall dataframe
    summary_dfs: dict[str, pd.DataFrame] = {}
    for pipeline in tqdm(pipelines):
        pipeline_path = join(pipelines_path, pipeline)

        # Determine paths & check consistent length
        measurement_paths = {}

        wattmeter_paths = select_from_list(
            os.listdir(pipeline_path),
            lambda x: x.endswith(".tsv"),
            lambda x: join(pipeline_path, x),
        )
        measurement_paths = add_filled(measurement_paths, "wattmeter", wattmeter_paths)

        execution_paths = select_from_list(
            os.listdir(pipeline_path),
            lambda x: x.startswith("execution_trace"),
            lambda x: join(pipeline_path, x),
        )
        measurement_paths = add_filled(
            measurement_paths, "execution_trace", execution_paths
        )

        co2footprint_trace_paths = select_from_list(
            os.listdir(pipeline_path),
            lambda x: x.startswith("co2footprint_trace"),
            lambda x: join(pipeline_path, x),
        )
        measurement_paths = add_filled(
            measurement_paths, "plugin", co2footprint_trace_paths
        )

        live_session_paths = select_from_list(
            os.listdir(pipeline_path),
            lambda x: (
                x.startswith("co2footprint_data")
                and (x.endswith(".json") or x.endswith(".yaml"))
            ),
            lambda x: join(pipeline_path, x),
        )
        measurement_paths = add_filled(measurement_paths, "session", live_session_paths)

        for session_label, dir_name in (
            ("session_post_run", "post_run"),
            ("session_post_run_linear_fit", "post_run_linear_fit"),
            ("session_post_run_quadratic_fit", "post_run_quadratic_fit"),
        ):
            pr_path = join(pipeline_path, dir_name)
            if os.path.isdir(pr_path):
                pr_session_paths = select_from_list(
                    os.listdir(pr_path),
                    lambda x: x.startswith("co2footprint_data") and x.endswith(".json"),
                    lambda x: join(pr_path, x),
                )
                measurement_paths = add_filled(
                    measurement_paths, session_label, pr_session_paths
                )

        rapl_paths = select_from_list(
            os.listdir(pipeline_path),
            lambda x: x.startswith("rapl_"),
            lambda x: join(pipeline_path, x),
        )
        measurement_paths = add_filled(measurement_paths, "rapl", rapl_paths)

        # Post-run trace files — same format as live plugin, summarized with summarize_co2trace.
        # Labels start with "plugin_" so they fall into the existing "plugin" match case.
        for post_run_label, dir_name in (
            ("plugin_post_run", "post_run"),
            ("plugin_post_run_linear_fit", "post_run_linear_fit"),
            ("plugin_post_run_quadratic_fit", "post_run_quadratic_fit"),
        ):
            pr_path = join(pipeline_path, dir_name)
            if os.path.isdir(pr_path):
                pr_trace_paths = select_from_list(
                    os.listdir(pr_path),
                    lambda x: x.startswith("co2footprint_trace"),
                    lambda x: join(pr_path, x),
                )
                if pr_trace_paths:
                    measurement_paths = add_filled(
                        measurement_paths, post_run_label, pr_trace_paths
                    )

        # Use all given ichnos models
        for ichnos_model in ichnos_models:
            model_path = join(pipeline_path, ichnos_model)
            if not os.path.isdir(model_path):
                continue

            # Find all Ichnos summary files inside this model folder
            ichnos_paths = select_from_list(
                os.listdir(model_path),
                lambda x: (
                    x.startswith("ichnos_")
                    and x.endswith("-summary.txt")
                    and not x.endswith("-detailed-summary.txt")
                ),
                lambda x: join(model_path, x),
            )
            measurement_paths = add_filled(
                measurement_paths, ichnos_model, ichnos_paths
            )

        is_parallel = _is_parallel_run(run_name)

        if is_parallel:
            num_counts = {lbl: len(p) for lbl, p in measurement_paths.items()}
            if len(set(num_counts.values())) != 1:
                logger.log(
                    f"Inconsistent file counts in parallel run '{run_name}': "
                    f"{num_counts}",
                    level="WARNING",
                )
        else:
            check_num_runs(measurement_paths)

        # Collect lines for final tables
        for label, paths in measurement_paths.items():
            if label not in summary_dfs:
                summary_dfs[label] = pd.DataFrame()

            if is_parallel:
                batches = _detect_parallel_batches(paths, threshold_s=1.0)
                how = "mean" if label in ("wattmeter", "rapl") else "sum"
            else:
                batches = [[p] for p in paths]
                how = "mean"  # unused — each batch has exactly 1 file

            match label.split("_")[0]:
                case "wattmeter":
                    for batch in batches:
                        batch_dfs = [
                            summarize_wattmeter(p, run_name, machine, background_W)
                            for p in batch
                        ]
                        summary_dfs[label] = pd.concat(
                            [summary_dfs[label], _aggregate_batch_rows(batch_dfs, how)],
                            ignore_index=True,
                        )

                case "execution":
                    for batch in batches:
                        batch_dfs = [
                            summarize_execution_trace(p, run_name, machine, pipeline)
                            for p in batch
                        ]
                        agg = _aggregate_batch_rows(batch_dfs, how)
                        if len(batch) > 1:
                            # Recompute concurrent metrics on the combined task set so the
                            # sweep-line runs across all parallel instances together rather
                            # than summing per-instance time-weighted means.
                            raw = pd.concat(
                                [pd.read_csv(p) for p in batch], ignore_index=True
                            )
                            raw[r"%cpu"] /= 100
                            tsv = time_specific_usage(
                                raw, [r"%cpu", "cpus", "memory", "peak_rss"]
                            )
                            T = tsv["dt"].sum()
                            agg["cpus_concurrent"] = (
                                tsv["cpus_in_use"] * tsv["dt"]
                            ).sum() / T
                            agg["cpu_usage_concurrent[CPUs]"] = (
                                tsv[r"%cpu_in_use"] * tsv["dt"]
                            ).sum() / T
                            agg["memory_concurrent[GB]"] = (
                                (tsv["memory_in_use"] * tsv["dt"]).sum() / T / 1e9
                            )
                            agg["peak_rss_concurrent[GB]"] = (
                                (tsv["peak_rss_in_use"] * tsv["dt"]).sum() / T / 1e9
                            )
                        summary_dfs[label] = pd.concat(
                            [summary_dfs[label], agg],
                            ignore_index=True,
                        )

                case "plugin":
                    for batch in batches:
                        batch_dfs = [
                            summarize_co2trace(p, run_name, machine, pipeline=pipeline)
                            for p in batch
                        ]
                        summary_dfs[label] = pd.concat(
                            [summary_dfs[label], _aggregate_batch_rows(batch_dfs, how)],
                            ignore_index=True,
                        )

                case "session":
                    for batch in batches:
                        batch_dfs = [
                            summarize_co2session(
                                p, run_name, machine, pipeline=pipeline
                            )
                            for p in batch
                        ]
                        summary_dfs[label] = pd.concat(
                            [summary_dfs[label], _aggregate_batch_rows(batch_dfs, how)],
                            ignore_index=True,
                        )

                case "ichnos":
                    for batch in batches:
                        batch_dfs = [
                            summarize_ichnos(
                                p, run_name, machine=machine, pipeline=pipeline
                            )
                            for p in batch
                        ]
                        summary_dfs[label] = pd.concat(
                            [summary_dfs[label], _aggregate_batch_rows(batch_dfs, how)],
                            ignore_index=True,
                        )

                case "rapl":
                    for batch in batches:
                        batch_dfs = [
                            summarize_rapl(
                                p,
                                run_name,
                                machine=machine,
                                pipeline=pipeline,
                                background_W=background_rapl_W,
                                background_cores_W=background_rapl_cores_W,
                                background_ram_W=background_rapl_ram_W,
                            )
                            for p in batch
                        ]
                        summary_dfs[label] = pd.concat(
                            [summary_dfs[label], _aggregate_batch_rows(batch_dfs, how)],
                            ignore_index=True,
                        )

    # --- 3. Finalize combined summary table -------------------------------
    summary_dir = join(run_path, "summaries")
    os.makedirs(summary_dir, exist_ok=True)
    for label, df in summary_dfs.items():
        save_clean_df(df, join(summary_dir, f"summary_{label}_runs.tsv"), "timestamp")

    return summary_dir, summary_dfs


def summarize_folder(
    dir_path: str,
    machine: str,
    background_name: str | None = None,
    ichnos_models: list[str] = ["ichnos_baseline", "ichnos_linear", "ichnos_minmax"],
    ignored_pipelines: list[str] = [],
) -> List[tuple[str, dict[str, pd.DataFrame]]]:
    """
    Summarize the energy measurements from several benchmarking runs.

    :param dir_path: Path to the benchmarking runs.
    :type dir_path: str
    :param machine: Machine name of the run.
    :type machine: str
    :param background_name: Name of the background run (default: None).
    :type background_name: str | None
    :param ichnos_models: Which models of Ichnos should be determined (default: ["ichnos_baseline", "ichnos_linear", "ichnos_minmax"]).
    :type ichnos_models: list[str]
    :param ignored_pipelines: Pipelines that are to be ignored during summary (default: ["idle", "login"]).
    :type ignored_pipelines: list[str]
    :return: The path to the summary directory & a dictionary with all dataframes that were created.
    :rtype: tuple[str, dict[str, DataFrame]]
    """
    results = []
    for root, folders, files in os.walk(dir_path):
        if os.path.isdir(join(root, "background")) and os.path.isdir(
            join(root, "pipelines")
        ):
            logger.log(f"Summarizing {root}...")
            result = summarize_run_summary_tables(
                root, machine, background_name, ichnos_models, ignored_pipelines
            )
            results.append(result)
    return results


def summarize_version(version_path: str, ignored_runs: list[str] = []) -> pd.DataFrame:
    """
    Summarize a benchmarking version with all runs.

    :param version_path: The path to a version directory.
    :type version_path: str
    :param ignored_runs: Ignored runs.
    :type ignored_runs: list[str]
    :return: All contained summary dataframes combined.
    :rtype: DataFrame
    """
    summaries = []
    for root, folders, files in os.walk(version_path):
        summary_dir = join(root, "summaries")
        if os.path.isdir(summary_dir):
            summaries += [
                join(summary_dir, file)
                for file in os.listdir(summary_dir)
                if "_".join(file.split("_")[1:-1]) not in ignored_runs
            ]
    summaries = [pd.read_csv(summary_path, sep="\t") for summary_path in summaries]
    version_summary_df = pd.concat(summaries).reset_index()

    version_summary_df.to_csv(join(version_path, "version_summary.tsv"), sep="\t")

    return version_summary_df


# --- CLI --------------------------------------------------------------------
argparser = argparse.ArgumentParser("Benchmarking summarizer")
argparser.add_argument("-d", "--dir")
argparser.add_argument("-p", "--path")
argparser.add_argument("-m", "--machine")
argparser.add_argument("-bg", "--background", default=None)
argparser.add_argument(
    "-ic",
    "--ichnos",
    nargs="+",
    default=["ichnos_baseline", "ichnos_linear", "ichnos_minmax"],
)
argparser.add_argument("-i", "--ignored", nargs="+", default=[])
argparser.add_argument("-v", "--version_summary", action=argparse.BooleanOptionalAction)

if __name__ == "__main__":
    args = argparser.parse_args()
    assert args.dir or args.path, (
        "One path, either to a experiment directory or run directory must be given."
    )

    if args.path:
        results = summarize_run_summary_tables(
            args.path, args.machine, args.background, args.ichnos, args.ignored
        )
    elif args.dir:
        if args.version_summary:
            result = summarize_version(args.dir, args.ignored)
        else:
            results = summarize_folder(
                args.dir, args.machine, args.background, args.ichnos, args.ignored
            )
