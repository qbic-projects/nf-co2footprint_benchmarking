"""Calculate CPU and memory utilization of single runs from co2footprint_data JSON files.

Scans a run directory (recursively) for provenance files matching a filename
pattern, collects the leaf ``workflowLevel == "task"`` nodes, and accumulates
each task's start/complete events into time periods where the summed resource
utilization is constant.

Usage:
    uv run python -m scripts.evaluation.resource_stats -d <RUN_DIR> [-p <PATTERN>] [-s ...] [-o <OUT>] [-f <FIGURE>]
"""

import argparse
import json
import os
import re
from collections import defaultdict
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any

import matplotlib.pyplot as plt
import yaml
import pandas as pd

DEFAULT_PATTERN = r"co2footprint_data_.*\.json"
DEFAULT_STATS = ["%cpu", "cpus", "memory", "rss"]
GB = 10**9


def _parse_time(s: str) -> datetime:
    """Parse an ISO-8601 timestamp into an aware UTC datetime."""
    if s == "-":
        s = "0" 
    
    x = None
    try:
        x = int(s)
    except ValueError:
        pass

    if x is not None:
        x = int(x / 1000)
        return datetime.fromtimestamp(x).astimezone(UTC)
    else:
        return datetime.fromisoformat(s).astimezone(UTC)

def _get_value(entry) -> Any:
    """Return the value of a dictionary if one is passed with 'value' entry."""
    if isinstance(entry, dict) and "value" in entry:
        return entry.get("value")
    else:
        return entry

def _stat(node: dict, key: str) -> float | None:
    """Return the numeric value of a resource field, or None if absent."""
    val = _get_value(node.get(key))
    return float(val) if val is not None else None


def collect_tasks(node: dict[str, Any], level: str = "task") -> list[dict]:
    """Recursively yield nodes whose workflowLevel matches ``level``."""
    wf = node.get("workflowLevel")
    tasks = []
    if isinstance(wf, dict) and _get_value(wf) == level:
        tasks.append(node)
    for child in node.get("hasPart", []):
        tasks += collect_tasks(child, level)
    
    return tasks


def search_files(run_dir: str, pattern: str) -> list[str]:
    """Load every JSON file under ``run_dir`` whose name matches ``pattern``."""
    prog = re.compile(pattern)
    file_paths = []
    for root, _, names in os.walk(run_dir):
        for name in names:
            if prog.fullmatch(name):
                file_path = os.path.join(root, name)
                file_paths.append(file_path)

    return file_paths

def load_files(file_paths: list[str]) -> list[pd.DataFrame|dict[str, Any]]:
    loaded_files = []
    for file_path in file_paths:
        if file_path.endswith(".json"):
            with open(file_path) as f:
                loaded_files.append(json.load(f))
        else:
            loaded_files.append(
                pd.read_csv(file_path, delimiter=",")
            )

    return loaded_files


def compute_stats(
    files: list[pd.DataFrame|dict[str, Any]], stats: list[str]
) -> list[dict[str, Any]]:
    """Build ordered time periods with summed resource utilization.

    Each task adds its stats at ``start`` and subtracts them at ``complete``.
    Between consecutive event timestamps the running totals are constant.
    """
    # event timestamp -> {stat: signed delta}
    deltas: dict[datetime, dict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )

    for data in files:
        if isinstance(data, pd.DataFrame):
            tasks = data.to_dict('records')
        else:
            tasks = collect_tasks(data)

        for task in tasks:
            start_raw = _get_value(task.get("start"))
            complete_raw = _get_value(task.get("complete"))
            if start_raw is None or complete_raw is None:
                continue
            start = _parse_time(start_raw)
            complete = _parse_time(complete_raw)
            for stat in stats:
                val = _stat(task, stat)
                if val is None:
                    continue
                deltas[start][stat] += val
                deltas[complete][stat] -= val

    if not deltas:
        return []

    periods = []
    running: dict[str, float] = defaultdict(float)
    prev = None
    for ts in sorted(deltas):
        if prev is not None:
            period = {"start": prev, "end": ts}
            period.update({stat: running[stat] for stat in stats})
            periods.append(period)
        for stat, delta in deltas[ts].items():
            running[stat] += delta
        prev = ts
    return periods


def _fmt_ts(dt: datetime) -> str:
    """Format a datetime as DD.MM.YYYY HH:MM:SS.<microseconds>."""
    return dt.strftime("%d.%m.%Y %H:%M:%S") + f".{dt.microsecond:06d}"


def _pretty(period: dict[str, Any], stats: list[str]) -> dict[str, Any]:
    """Format a period for human-readable output.

    Timestamps become DD.MM.YYYY HH:MM:SS.<us>, ``%cpu`` is reported as the
    ``cpu_utilization`` ratio, and byte-valued stats are shown in GB.
    """
    out = {"start": _fmt_ts(period["start"]), "end": _fmt_ts(period["end"])}
    for stat in stats:
        val = period[stat]
        if stat == "%cpu":
            out["cpu_utilization"] = val / 100
        elif stat in ("memory", "rss"):
            out[stat] = f"{val / GB:.9f}"
        else:
            out[stat] = val
    return out


def _serializable(period: dict[str, Any], stats: list[str]) -> dict[str, Any]:
    """Convert datetimes in a period to ISO-8601 strings for YAML output."""
    out = {}
    for key, val in period.items():
        out[key] = val.isoformat() if isinstance(val, datetime) else val
    return out


def _ylabel(stat: str) -> str:
    """Return a display label for a stat axis."""
    if stat == "%cpu":
        return "cpu_utilization"
    if stat in ("memory", "rss"):
        return f"{stat} (GB)"
    return stat


def _scale(stat: str, val: float) -> float:
    """Convert a stat value into its plotted unit."""
    if stat in ("memory", "rss"):
        return val / GB
    if stat == "%cpu":
        return val / 100
    return val


def _steps(periods: list[dict[str, Any]], stat: str) -> tuple[list, list]:
    """Build x/y step-points for a stat, holding each value until its period ends."""
    x = [p["start"] for p in periods] + [periods[-1]["end"]]
    y = [p[stat] for p in periods] + [periods[-1][stat]]
    return x, [_scale(stat, v) for v in y]


def _avg_max(periods: list[dict[str, Any]], stat: str) -> tuple[float, float]:
    """Return the time-weighted average and the maximum of a stat."""
    durations = [(p["end"] - p["start"]).total_seconds() for p in periods]
    vals = [_scale(stat, p[stat]) for p in periods]
    total = sum(durations)
    avg = sum(v * d for v, d in zip(vals, durations)) / total if total else 0.0
    return avg, max(vals)


def plot_periods(
    periods: list[dict[str, Any]], stats: list[str], output_path: str, title: str
) -> None:
    """Render a step-plot of the utilization periods and save to ``output_path``."""
    fig, axes = plt.subplots(len(stats), 1, figsize=(12, 3 * len(stats)), sharex=True)
    if len(stats) == 1:
        axes = [axes]
    # exclude idle gaps (all stats zero) from the time-weighted average
    active = [p for p in periods if any(p[s] for s in stats)] or periods
    for ax, stat in zip(axes, stats):
        x, y = _steps(periods, stat)
        ax.step(x, y, where="post", linewidth=1.0, label=_ylabel(stat))
        avg, mx = _avg_max(active, stat)
        ax.axhline(avg, color="tab:green", linestyle="--", linewidth=1.0,
                   label=f"avg {avg:.3g}")
        ax.axhline(mx, color="tab:red", linestyle=":", linewidth=1.0,
                   label=f"max {mx:.3g}")
        ax.set_ylabel(_ylabel(stat))
        ax.grid(True, which="both", alpha=0.3)
        ax.legend(loc="upper right", fontsize="small")
    axes[0].set_title(title)
    axes[-1].set_xlabel("time")
    fig.autofmt_xdate()
    fig.tight_layout()
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    fig.savefig(output_path, dpi=150)
    plt.close(fig)


def main(
    run_dir: str, pattern: str, stats: list[str], output_path: str | None,
    pretty_print: bool, figure: str | None,
) -> None:
    if figure is None:
        figure = os.path.join("out", "figures", "resource_utilization", os.path.basename(run_dir) + ".png")
    """Load provenance files, compute utilization periods, and dump as YAML."""
    file_paths = search_files(run_dir, pattern)
    files = load_files(file_paths)
    periods = compute_stats(files, stats)
    if figure and periods:
        title = os.path.basename(os.path.normpath(run_dir))
        plot_periods(periods, stats, figure, title)
    if pretty_print:
        payload = [_pretty(p, stats) for p in periods]
    else:
        payload = [_serializable(p, stats) for p in periods]
    text = yaml.safe_dump(payload, default_flow_style=False)
    if output_path:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        with open(output_path, "w") as f:
            f.write(text)
    else:
        print(text)


argparser = argparse.ArgumentParser("resource_stats")
argparser.add_argument(
    "-d", "--dir", dest="run_dir", required=True, help="Run directory to scan recursively."
)
argparser.add_argument(
    "-p", "--pattern", default=DEFAULT_PATTERN,
    help="Regex matched against filenames in the run directory.",
)
argparser.add_argument(
    "-s", "--stats", nargs="+", default=DEFAULT_STATS,
    help="Resource stats to extract.",
)
argparser.add_argument(
    "-o", "--output_path", help="Write YAML output to this file instead of stdout."
)
argparser.add_argument(
    "-pp", "--pretty_print", action="store_true",
    help="Human-readable output: formatted timestamps, cpu_utilization ratio, GB memory.",
)
argparser.add_argument(
    "-f", "--figure", help="Save a step-plot of the utilization to this file.",
)

if __name__ == "__main__":
    args = argparser.parse_args()
    main(**vars(args))