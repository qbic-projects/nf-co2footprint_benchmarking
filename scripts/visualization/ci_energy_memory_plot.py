"""
Create CI and memory optimization plots from co2footprint_data JSON files.

Mimics the CI plot and memory optimization plot from the nf-co2footprint HTML report,
in the report's own style (saved as a 170 mm wide PDF).

Usage:
    uv run python -m scripts.visualization.ci_energy_memory_plot \\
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
LINE_WIDTH = 1.8  # all step lines
REPORT_PLOT_BG = "#FCFEFF"
REPORT_GRID_X = ((36 / 255, 64 / 255, 87 / 255), 0.08)  # (rgb, alpha)
REPORT_GRID_Y = ((13 / 255, 106 / 255, 140 / 255), 0.12)  # hsla(195, 83%, 30%, 0.12)
REPORT_LEGEND_EDGE = (36 / 255, 64 / 255, 87 / 255, 0.20)
REPORT_TICK = "#444444"  # Plotly's default text color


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
        raw_records = _find(data, "carbon_intensity_records")
        if "itemListElement" in raw_records:
            # Newer plugin versions (RO-Crate ItemList of observations) store
            # UTC timestamps ("...Z") directly.
            raw_ci_records = sorted(
                (_parse_iso(item["item"]["observationDate"]), item["item"]["value"])
                for item in raw_records["itemListElement"]
            )
        else:
            shift = _local_utc_offset(data)
            raw_ci_records = sorted(
                [
                    (
                        _parse_iso(time + ":00.000Z", shift)
                        if isinstance(time, str)
                        else time,
                        ci,
                    )
                    for time, ci in raw_records.items()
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


def _draw_step(ax, x, y, color, label, fill=True, linewidth=2.0, fill_alpha=0.24):
    ax.step(x, y, where="post", color=color, linewidth=linewidth, label=label)
    if fill:
        ax.fill_between(x, y, step="post", color=color, alpha=fill_alpha, linewidth=0)


def _report_axes_style(ax, grid_y=True):
    """Plotly look of the HTML report: very light plot background, no axis
    lines, light grid lines on both axes, grey tick labels."""
    ax.set_facecolor(REPORT_PLOT_BG)
    for spine in ax.spines.values():
        spine.set_visible(False)
    # alpha passed separately: the paper style's grid.alpha would override
    # an alpha given in the color.
    ax.grid(
        True, axis="x", color=REPORT_GRID_X[0], alpha=REPORT_GRID_X[1], linewidth=1.0
    )
    if grid_y:
        ax.grid(
            True,
            axis="y",
            color=REPORT_GRID_Y[0],
            alpha=REPORT_GRID_Y[1],
            linewidth=1.0,
        )
    else:
        ax.grid(False, axis="y")
    ax.set_axisbelow(True)
    ax.tick_params(axis="both", length=0, labelsize=16, colors=REPORT_TICK, pad=6)


def _report_legend(ax, handles, loc="upper right"):
    """Legend as in the report: semi-transparent white box with a thin
    border (top right by default)."""
    leg = ax.legend(
        handles=handles,
        loc=loc,
        fontsize=15,
        handlelength=1.6,
        frameon=True,
        fancybox=False,
        borderaxespad=0.5,
    )
    # Face and edge alpha set via RGBA: framealpha would apply to both.
    leg.get_frame().set_alpha(None)
    leg.get_frame().set_facecolor((1, 1, 1, 0.8))
    leg.get_frame().set_edgecolor(REPORT_LEGEND_EDGE)
    leg.get_frame().set_linewidth(1.0)
    return leg


def plot_combined_report(
    data_left,
    data_right,
    output_path=None,
    titles=("Original memory requests", "Reduced memory requests"),
):
    """
    2x2 grid of the HTML report's CI/energy and memory plots for two runs,
    styled like the report itself (colors, line widths, fills, light plot
    background with grid lines on both axes, boxed legends, axis titles and
    units). 13-inch canvas scaled to GigaScience's 170 mm page width.

      Row 0 - carbon intensity (left axis, step line) and the energy of the
              running tasks (right axis, filled step), in Wh like row 1
      Row 1 - memory energy of the running tasks: requested
              memory vs. recommended (1.2 x the process's peak RSS)

    Unlike the report, the x-axis is the time since the first task started,
    with the same range in all panels so the runtimes are directly
    comparable; each row shares its y-scales.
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
        gridspec_kw={"hspace": 0.2, "wspace": 0.06},
    )
    fig.patch.set_facecolor("white")
    energy_axes = []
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

        ax_ci, ax_mem = axes[0, col], axes[1, col]
        _report_axes_style(ax_ci)
        _report_axes_style(ax_mem)

        # Energy on the right-hand axis, in Wh like the memory energy below.
        ax_en = ax_ci.twinx()
        _report_axes_style(ax_en, grid_y=False)
        ax_en.grid(False, axis="x")
        _draw_step(
            ax_en,
            t_energy,
            energy["energy"],
            ENERGY_COLOR,
            "Energy consumption",
            linewidth=LINE_WIDTH,
        )
        energy_axes.append(ax_en)

        # Carbon intensity on the left-hand axis, drawn above the energy; its
        # records start at the full hour before the first task (clipped at 0).
        ax_ci.set_zorder(ax_en.get_zorder() + 1)
        ax_ci.patch.set_visible(False)
        ax_en.patch.set_visible(True)
        ax_en.set_facecolor(REPORT_PLOT_BG)
        if ci_records["time"]:
            _draw_step(
                ax_ci,
                _hours_since(ci_records["time"], t0),
                ci_records["ci"],
                CI_COLOR,
                "Carbon intensity",
                fill=False,
                linewidth=LINE_WIDTH,
            )

        # Memory fills at Plotly's default fill opacity, as in the report.
        t_mem = _hours_since(memory["time"], t0)
        _draw_step(
            ax_mem,
            t_mem,
            memory["allocated"],
            ALLOCATED_COLOR,
            "Requested",
            linewidth=LINE_WIDTH,
            fill_alpha=0.5,
        )
        _draw_step(
            ax_mem,
            t_mem,
            memory["hypothetical"],
            HYPOTHETICAL_COLOR,
            "Recommended",
            linewidth=LINE_WIDTH,
            fill_alpha=0.5,
        )

        ax_ci.set_title(title, fontsize=19, pad=12, color="black")
        ax_mem.set_xlabel("Time since workflow start (h)", fontsize=17, color="black")

    # Same x-range everywhere; shared y-scales per row, all from 0.
    ci_hi = max(
        max(ci_records_left["ci"], default=0), max(ci_records_right["ci"], default=0)
    )
    en_hi = max(ax.get_ylim()[1] for ax in energy_axes)
    for ax in energy_axes:
        ax.set_ylim(0, en_hi)
    energy_axes[0].tick_params(axis="y", labelright=False)
    energy_axes[1].set_ylabel("Energy (Wh)", fontsize=17, color="black")
    for ax in axes.flat:
        ax.set_xlim(0, t_max)
        ax.xaxis.set_major_locator(MultipleLocator(2))
    axes[0, 0].set_ylim(0, ci_hi * 1.08)
    axes[1, 0].set_ylim(bottom=0)
    axes[0, 0].set_ylabel("Carbon intensity (g/kWh)", fontsize=17, color="black")
    axes[1, 0].set_ylabel("Memory Energy (Wh)", fontsize=17, color="black")

    for ax, label in zip(axes.flat, ["(a)", "(b)", "(c)", "(d)"]):
        _panel_label(ax, label, fontsize=19, dx=-0.02, dy=1.03)
        ax.texts[-1].set_ha("right")

    # Legends in the empty upper right of the right panels (the run with
    # reduced requests ends after ~9 h), one per row; the memory labels are
    # short so that the legend stays clear of the curves.
    _report_legend(
        axes[0, 1],
        [
            *axes[0, 1].get_legend_handles_labels()[0],
            *energy_axes[1].get_legend_handles_labels()[0],
        ],
    )
    _report_legend(axes[1, 1], axes[1, 1].get_legend_handles_labels()[0])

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
