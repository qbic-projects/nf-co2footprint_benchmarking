"""
Create CI and memory optimization plots from co2footprint_data JSON files.

Mimics the CI plot and memory optimization plot from the nf-co2footprint HTML report,
in the matplotlib style of the other paper figures (saved as a 170 mm wide PDF).

Usage:
    uv run python -m scripts.visualization.html_report_plot \\
        co2footprint_data_A.json co2footprint_data_B.json [output.pdf]
"""

import json
import math
import os
import sys
from datetime import UTC, datetime
from typing import Any

import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

from scripts.visualization.paper_visualizations import _panel_label, _save_fig

# Colors of the nf-co2footprint HTML report, so the figure resembles it.
ENERGY_COLOR = "#F4A21F"
CI_COLOR = "#0D6A8A"
ALLOCATED_COLOR = "#0D6A8A"
HYPOTHETICAL_COLOR = "#E76F51"


def _parse_iso(s: str, shift: str = "+00:00") -> datetime:
    return datetime.fromisoformat(s.replace("Z", shift)).astimezone(UTC)


def _local_utc_offset(session: dict[str, Any]) -> str:
    """UTC offset ("+HH:MM") of the machine that wrote the session, from its
    start time given both in UTC ("value") and in local time ("readable")."""
    start = session["start"]
    utc = datetime.fromisoformat(start["value"].replace("Z", ""))
    local = datetime.fromisoformat(start["additionalProperty"]["readable"])
    minutes = round((local - utc).total_seconds() / 60)
    sign = "+" if minutes >= 0 else "-"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def _find(entry: dict[str, Any], key: str) -> Any:
    """Find a nested value by key. Returns raw value or value field."""
    val = entry.get(key)
    if val is None:
        return None
    if isinstance(val, dict):
        return val.get("raw") or val.get("value")
    return val


def _extract_events(data: dict[str, Any], powerdraw_memory: float | None = None):
    """Extract task events and carbon_intensity_records from co2footprint_data JSON.

    Returns (events, ci_records) where:
      - events: list of task-time-point dicts (for energy/memory sweeps)
      - ci_records: list of {"time": datetime, "carbon_intensity": float} from session level
    """
    if powerdraw_memory is None:
        powerdraw_memory = float(_find(data, "powerdraw_memory") or 0.3725)

    ci_records = {"time": [], "ci": []}
    workflow_level = _find(data, "workflowLevel")
    if workflow_level == "session":
        # Extract step-like CI records from session level. Their keys are
        # local wall-clock hours without an offset; the offset is the one of
        # the run's machine, read off the session start (UTC value vs. local
        # "readable" time) instead of being hard-coded.
        shift = _local_utc_offset(data)
        raw_ci_records = sorted(
            [
                (
                    _parse_iso(time + ":00.000Z", shift)
                    if isinstance(time, str)
                    else time,
                    ci,
                )
                for time, ci in _find(data, "carbon_intensity_records").items()
            ]
        )
        prev_ci = raw_ci_records[0][1]
        for time, ci in raw_ci_records:
            ci_records["time"].append(time)
            ci_records["ci"].append(prev_ci)

            ci_records["time"].append(time)
            ci_records["ci"].append(float(ci))
            prev_ci = ci

    events = []
    for part in data.get("hasPart", []):
        workflow_level = _find(part, "workflowLevel")
        if workflow_level == "process":
            # Extract raw values
            task_values = []
            max_process_peak_rss = 0
            for task in part.get("hasPart", []):
                p_start_raw = _find(task, "start")
                p_complete_raw = _find(task, "complete")

                if p_start_raw is None or p_complete_raw is None:
                    continue

                try:
                    p_start = _parse_iso(p_start_raw)
                    p_complete = _parse_iso(p_complete_raw)
                except (ValueError, TypeError):
                    continue

                duration_s = max((p_complete - p_start).total_seconds(), 0)
                duration_h = duration_s / 3600.0

                energy_consumption = float(_find(task, "energy_consumption") or 0.0)
                raw_energy_memory = float(_find(task, "raw_energy_memory") or 0.0)
                task_values.append(
                    {
                        "time": p_start,
                        "duration_h": duration_h,
                        "energy_consumption": energy_consumption,
                        "raw_energy_memory": raw_energy_memory,
                    }
                )

                task_values.append(
                    {
                        "time": p_complete,
                        "duration_h": -1 * duration_h,
                        "energy_consumption": -1 * energy_consumption,
                        "raw_energy_memory": -1 * raw_energy_memory,
                    }
                )

                max_process_peak_rss = max(
                    max_process_peak_rss, _find(task, "peak_rss")
                )

            # Calculate hypothetical energy; like the HTML report, the
            # recommendation is 1.2 x peak RSS rounded up to whole GB.
            memory_recommendation_gb = math.ceil(
                (max_process_peak_rss / (1000**3)) * 1.2
            )
            for task_value in task_values:
                hypothetical_energy = (
                    powerdraw_memory
                    * memory_recommendation_gb
                    * task_value["duration_h"]
                )
                task_value["hypothetical_energy"] = hypothetical_energy
                events.append(task_value)
        elif workflow_level != "task":
            sub_events, _ = _extract_events(part, powerdraw_memory)
            events += sub_events

    events.sort(key=lambda r: r["time"])
    if ci_records["time"]:
        ci_records["time"].append(events[-1]["time"])
        ci_records["ci"].append(ci_records["ci"][-1])

    return events, ci_records


def _build_energy_stepwise_data(events):
    """
    Build stepwise CI+energy data by merging task-level events with session-level CI records.

    Timeline is the sorted union of:
      - task event times (energy changes at start/complete)
      - CI record timestamps (CI changes stepwise)

    Returns dict with keys 'time', 'ci', 'energy', each sorted lists of (datetime, value).
    """
    time, energy = [], []
    cumulative_energy = 0.0

    for event in events:
        cumulative_energy += event["energy_consumption"]

        time.append(event["time"])
        energy.append(cumulative_energy)

    return {"time": time, "energy": energy}


def _build_memory_stepwise_data(events):
    """
    Build stepwise data for the memory plot via sweep.

    At run start: allocated + hypothetical memory energy added to running totals.
    At run complete: allocated + hypothetical memory energy subtracted.

    Returns dict with keys 'allocated' and 'hypothetical', each list of (datetime, value) tuples.
    """
    time, alloc, hypo = [], [], []
    alloc_cumul, hypo_cumul = 0.0, 0.0
    for event in events:
        alloc_cumul += event["raw_energy_memory"]
        hypo_cumul += event["hypothetical_energy"]

        time.append(event["time"])
        alloc.append(alloc_cumul)
        hypo.append(hypo_cumul)
    return {"time": time, "allocated": alloc, "hypothetical": hypo}


def _hours_since(times, t0):
    return [(t - t0).total_seconds() / 3600 for t in times]


def _draw_step(ax, x, y, color, label, fill=True, linewidth=2.0):
    ax.step(x, y, where="post", color=color, linewidth=linewidth, label=label)
    if fill:
        ax.fill_between(x, y, step="post", color=color, alpha=0.24, linewidth=0)


def plot_combined_report(
    data_left,
    data_right,
    output_path=None,
    titles=("Original memory requests", "Reduced memory requests"),
):
    """
    2x2 grid of the HTML report's CI/energy and memory plots for two runs,
    in the style of the other paper figures (scripts.visualization.
    paper_visualizations): 13-inch canvas scaled to GigaScience's 170 mm
    page width, so 16-19 pt fonts end up at 8-10 pt.

      Row 0 - energy of the running tasks (nf-co2footprint default model,
              filled step) with the carbon intensity on a right-hand axis
      Row 1 - memory energy of the running tasks: allocated (requested
              memory) vs. hypothetical (1.2 x the process's peak RSS)

    The x-axis is the time since the first task started, shared across
    both columns so the runtimes are directly comparable; each row shares
    its y-scale.
    """
    events_left, ci_records_left = _extract_events(data_left)
    events_right, ci_records_right = _extract_events(data_right)

    if not events_left or not events_right:
        raise ValueError(
            "Both JSON files must contain at least one valid run in hasPart[]."
        )

    fig, axes = plt.subplots(
        2,
        2,
        figsize=(13, 8.5),
        sharex=True,
        sharey="row",
        gridspec_kw={"hspace": 0.18, "wspace": 0.08},
    )
    ci_axes = []
    t_max = 0.0
    for col, (events, ci_records, title) in enumerate(
        [
            (events_left, ci_records_left, titles[0]),
            (events_right, ci_records_right, titles[1]),
        ]
    ):
        t0 = events[0]["time"]
        energy = _build_energy_stepwise_data(events)
        memory = _build_memory_stepwise_data(events)
        t_energy = _hours_since(energy["time"], t0)
        t_max = max(t_max, t_energy[-1])

        ax_en, ax_mem = axes[0, col], axes[1, col]
        _draw_step(ax_en, t_energy, energy["energy"], ENERGY_COLOR, "Energy")

        # Carbon intensity on a twin axis, drawn as a line only; its records
        # start at the full hour before the first task, so clip at t = 0.
        ax_ci = ax_en.twinx()
        ax_ci.spines["right"].set_visible(True)
        ax_ci.grid(False)
        if ci_records["time"]:
            _draw_step(
                ax_ci,
                _hours_since(ci_records["time"], t0),
                ci_records["ci"],
                CI_COLOR,
                "Carbon intensity",
                fill=False,
                linewidth=2.0,
            )
        ci_axes.append(ax_ci)

        t_mem = _hours_since(memory["time"], t0)
        _draw_step(ax_mem, t_mem, memory["allocated"], ALLOCATED_COLOR, "Allocated")
        _draw_step(
            ax_mem,
            t_mem,
            memory["hypothetical"],
            HYPOTHETICAL_COLOR,
            "Hypothetical\n(1.2 × peak RSS)",
        )

        ax_en.set_title(title, fontsize=19, pad=12)
        ax_mem.set_xlabel("Time since workflow start [h]", fontsize=18)

    # Shared scales: one CI scale on the right of (b) (the CI axis of (a)
    # has no spine of its own), then all panels from 0.
    ci_hi = max(
        max(ci_records_left["ci"], default=0), max(ci_records_right["ci"], default=0)
    )
    for ax in ci_axes:
        ax.set_ylim(0, ci_hi * 1.08)
    ci_axes[0].spines["right"].set_visible(False)
    ci_axes[0].tick_params(axis="y", right=False, labelright=False)
    ci_axes[1].tick_params(axis="y", labelsize=16)
    ci_axes[1].set_ylabel("Carbon intensity [gCO₂e/kWh]", fontsize=18)
    for ax in axes.flat:
        ax.set_xlim(0, t_max)
        ax.set_ylim(bottom=0)
        ax.xaxis.set_major_locator(MultipleLocator(2))
        ax.tick_params(axis="both", labelsize=16)
    axes[0, 0].set_ylabel("Energy of running\ntasks [Wh]", fontsize=18)
    axes[1, 0].set_ylabel("Memory energy of\nrunning tasks [Wh]", fontsize=18)

    for ax, label in zip(axes.flat, ["(a)", "(b)", "(c)", "(d)"]):
        _panel_label(ax, label, fontsize=19, dx=-0.02, dy=1.03)
        ax.texts[-1].set_ha("right")

    # Compact frameless legends in the empty upper right of the right
    # panels (the reduced run ends after ~9 h), one per row.
    en_handles = [
        *axes[0, 0].get_legend_handles_labels()[0],
        *ci_axes[0].get_legend_handles_labels()[0],
    ]
    ci_axes[1].legend(
        handles=en_handles,
        loc="upper right",
        fontsize=16,
        handlelength=1.6,
        borderaxespad=0.3,
    )
    axes[1, 1].legend(
        handles=axes[1, 0].get_legend_handles_labels()[0],
        loc="upper right",
        fontsize=16,
        handlelength=1.6,
        borderaxespad=0.3,
    )

    if output_path:
        out_dir, filename = os.path.split(output_path)
        _save_fig(fig, os.path.splitext(filename)[0], out_dir or ".", max_width_mm=170)
        print(f"Figure saved to {os.path.splitext(output_path)[0]}.pdf")

    return fig


def main():
    if len(sys.argv) < 3 or sys.argv[1] in ("-h", "--help"):
        print(__doc__, file=sys.stderr)
        sys.exit(1)

    path_left = sys.argv[1]
    path_right = sys.argv[2]
    output_path = sys.argv[3] if len(sys.argv) >= 4 else None

    for p in (path_left, path_right):
        if not os.path.isfile(p):
            print(f"File not found: {p}", file=sys.stderr)
            sys.exit(1)

    with open(path_left) as f:
        data_left = json.load(f)
    with open(path_right) as f:
        data_right = json.load(f)

    try:
        plot_combined_report(data_left, data_right, output_path)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
