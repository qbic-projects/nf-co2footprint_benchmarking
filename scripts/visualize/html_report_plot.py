"""
Create CI and memory optimization plots from co2footprint_data JSON files.

Mimics the CI plot and memory optimization plot from the nf-co2footprint HTML report,
but uses matplotlib/seaborn instead of Plotly (JavaScript).

Usage:
    uv run python -m scripts.visualize.html_report_plot \\
        co2footprint_data_A.json co2footprint_data_B.json [output.png]
"""

import json
import os
import sys
from datetime import datetime, timezone
from typing import Any

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import seaborn as sns


def _parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _find(entry: dict[str, Any], key: str) -> Any:
    """Find a nested value by key. Returns raw value or value field."""
    val = entry.get(key)
    if val is None:
        return None
    if isinstance(val, dict):
        return val.get("raw") or val.get("value")
    return val


def _extract_events(data: dict[str, Any], powerdraw_memory: float|None = None) -> list[dict[str, Any]]:
    """Extract runs from co2footprint_data JSON. Returns (runs, powerdraw_memory)."""
    if powerdraw_memory is None:
        powerdraw_memory = float(_find(data, "powerdraw_memory") or 0.3725)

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

                carbon_intensity = float(_find(task, "carbon_intensity") or 0.0)
                energy_consumption = float(_find(task, "energy_consumption") or 0.0)
                raw_energy_memory = float(_find(task, "raw_energy_memory") or 0.0)
                task_values.append({
                    "time": p_start,
                    "carbon_intensity": carbon_intensity,
                    "duration_h": duration_h,
                    "energy_consumption": energy_consumption,
                    "raw_energy_memory": raw_energy_memory,
                })

                task_values.append({
                    "time": p_complete,
                    "carbon_intensity": carbon_intensity,
                    "duration_h": -1 * duration_h,
                    "energy_consumption": -1 * energy_consumption,
                    "raw_energy_memory": -1 * raw_energy_memory,
                })

                max_process_peak_rss = max(max_process_peak_rss, _find(task, "peak_rss"))
            
            # Calculate hypothetical energy
            peak_rss_gb = max_process_peak_rss / (1000**3)
            for task_value in task_values:
                hypothetical_energy = powerdraw_memory * peak_rss_gb * task_value["duration_h"]
                task_value["hypothetical_energy"] = hypothetical_energy
                events.append(task_value)
        elif workflow_level != "task":
            sub_events = _extract_events(part, powerdraw_memory)
            events += sub_events

    events.sort(key=lambda r: r["time"])
    return events


def _build_ci_stepwise_data(events, wf_ci):
    """
    Build stepwise data for the CI+energy plot via sweep.

    At each run start: CI changes to that run's value; cumulative energy increases.

    Returns dict with keys 'ci' and 'energy', each list of (datetime, value) tuples.
    """
    time, ci, energy = [], [], []
    cumulative_energy = 0.0

    for event in events:
        cumulative_energy += event["energy_consumption"]
        ci_val = event["carbon_intensity"] or wf_ci

        time.append(event["time"])
        ci.append(ci_val)
        energy.append(cumulative_energy)

    return {"time": time, "ci": ci, "energy": energy}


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


def _make_ci_energy_plot(ax, data, ci_color, en_color):
    """
    Draw CI + energy plot on ax with dual y-axes.

    Left y-axis:  Carbon intensity (g/kWh)  — step line
    Right y-axis: Energy (Wh)               — filled area + step line

    Returns the right-y-axis (twinx).
    """
    # CI → left y-axis
    ax.plot(data["time"], data["ci"],
            drawstyle="steps-post", linewidth=2.5, color=ci_color, label="CI")
    ax.set_ylabel("CI (g/kWh)", color=ci_color)
    ax.tick_params(axis="y", labelcolor=ci_color)
    ax.grid(True, alpha=0.15)

    # Energy → right y-axis
    ax_r = ax.twinx()
    ax_r.fill_between(data["time"], data["energy"], 0, facecolor=en_color, alpha=0.25)
    ax_r.plot(data["time"], data["energy"], drawstyle="steps-post", linewidth=2.5, color=en_color, label="Energy")
    ax_r.set_ylabel("Energy (Wh)", color=en_color)
    ax_r.tick_params(axis="y", labelcolor=en_color)

    return ax_r


def _make_memory_plot(ax, data, allocated_color, hypothetical_color):
    """
    Draw memory plot on ax with a single y-axis.

    y-axis: Memory energy (Wh)
    - Allocated: solid step line
    - Hypothetical: dashed step line
    """
    ax.plot(data["time"], data["allocated"],
            drawstyle="steps-post", linewidth=2.5, color=allocated_color, label="Allocated")
    ax.plot(data["time"], data["hypothetical"],
            drawstyle="steps-post", linewidth=2.5, color=hypothetical_color, linestyle="--", label="Hypothetical")
    ax.set_ylabel("Memory energy (Wh)")
    ax.grid(True, alpha=0.15)


def _setup_time_ax(ax):
    """Configure x-axis for datetime display."""
    ax.tick_params(axis="x", labelsize=10)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
    ax.grid(True, alpha=0.15)


def plot_combined_report(data_left, data_right, output_path=None):
    """
    Create 2x2 grid of CI and memory optimization plots.

      Row 0 ─ CI plots (dual y-axis: CI left, energy right)
      Row 1 ─ Memory plots (single y-axis, allocated + hypothetical)

    Shared x-axis across all 4 cells.
    y-axes sync: both datasets share the same scale per row.
    """
    sns.set_theme(context="notebook", style="white")
    plt.rcParams.update({
        "font.size": 12,
        "axes.titlesize": 14,
        "axes.labelsize": 12,
    })

    fig, axes = plt.subplots(
        nrows=2, ncols=2,
        figsize=(14.0, 10.0),
        gridspec_kw={"height_ratios": [1.0, 0.85]},
    )
    ax_ci_left = axes[0, 0]
    ax_ci_right = axes[0, 1]
    ax_mem_left = axes[1, 0]
    ax_mem_right = axes[1, 1]

    # --- Workflow-level metadata ---
    wf_ci_left = float(_find(data_left, "carbon_intensity") or 0)
    wf_ci_right = float(_find(data_right, "carbon_intensity") or 0)

    # --- Per-run data ---
    events_left = _extract_events(data_left)
    events_right = _extract_events(data_right)

    if not events_left or not events_right:
        raise ValueError("Both JSON files must contain at least one valid run in hasPart[].")

    # Colors matching HTML report palette
    ci_color = "darkblue"
    energy_color = "darkorange"

    # ---- Build stepwise data for both datasets ----
    data_left_ci = _build_ci_stepwise_data(events_left, wf_ci_left)
    data_left_mem = _build_memory_stepwise_data(events_left)
    data_right_ci = _build_ci_stepwise_data(events_right, wf_ci_right)
    data_right_mem = _build_memory_stepwise_data(events_right)

    # ---- Row 0: CI Plots (dual y-axis) ----

    # Plot A (left column) — shows both y-axes
    ax_en_left = _make_ci_energy_plot(ax_ci_left, data_left_ci, ci_color, energy_color)
    ax_en_left.set_ylabel("")
    ax_en_left.tick_params(axis="y", left=False, labelleft=False, right=False, labelright=False)

    ax_ci_left.set_title("CI & Energy — Dataset A")
    ax_ci_left.set_ylabel("CI (g/kWh)", color=ci_color)

    # Plot B (right column) — only right y-axis visible
    ax_en_right = _make_ci_energy_plot(ax_ci_right, data_right_ci, ci_color, energy_color)
    ax_en_right.set_ylabel("Energy (Wh)", color=energy_color)

    ax_ci_right.set_title("CI & Energy — Dataset B")
    ax_ci_right.set_ylabel("")          # remove CI label
    ax_ci_right.tick_params(axis="y", left=False, labelleft=False, right=False, labelright=False)

    # Sync y-axes: CI on left, Energy on right (from both datasets)
    ci_vals = data_left_ci["ci"] + data_right_ci["ci"]
    en_vals = data_left_ci["energy"] + data_right_ci["energy"]
    ci_lo, ci_hi = min(ci_vals), max(ci_vals)
    en_lo, en_hi = min(en_vals), max(en_vals)
    pad = 0.08

    ax_ci_left.set_ylim(0, ci_hi + (ci_hi - ci_lo) * pad)
    ax_ci_right.set_ylim(ax_ci_left.get_ylim())
    ax_en_left.set_ylim(0, en_hi + (en_hi - en_lo) * pad)
    ax_en_right.set_ylim(ax_en_left.get_ylim())

    # ---- Row 1: Memory Plots (single y-axis) ----
    allocated_color = "darkblue"
    hypothetical_color = "darkred"

    _make_memory_plot(ax_mem_left, data_left_mem, allocated_color, hypothetical_color)
    ax_mem_left.set_title("Memory Optimization — Dataset A")
    ax_mem_left.legend()

    _make_memory_plot(ax_mem_right, data_right_mem, allocated_color, hypothetical_color)
    ax_mem_right.set_title("Memory Optimization — Dataset B")
    ax_mem_right.set_ylabel("")         # hide memory label on right column
    ax_mem_right.tick_params(axis="y", left=False, labelleft=False)

    # Sync y-axis: memory energy from both datasets
    mem_vals = data_left_mem["allocated"] + data_left_mem["hypothetical"] + data_right_mem["allocated"] + data_right_mem["hypothetical"]
    mem_lo, mem_hi = min(mem_vals), max(mem_vals)
    pad = 0.08
    ax_mem_left.set_ylim(0, mem_hi + (mem_hi - mem_lo) * pad)
    ax_mem_right.set_ylim(ax_mem_left.get_ylim())

    # ---- Shared x-axis (bottom only) ----
    _setup_time_ax(ax_mem_left)
    _setup_time_ax(ax_mem_right)
    _setup_time_ax(ax_ci_right)
    ax_ci_left.tick_params(axis="x", bottom=False, labelbottom=False)
    fig.autofmt_xdate()

    fig.suptitle("CI & Memory Optimization — Comparison", fontsize=14, fontweight="bold", y=0.98)

    fig.tight_layout()

    if output_path:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        fig.savefig(output_path, dpi=600, bbox_inches="tight")
        print(f"Figure saved to {output_path}")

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