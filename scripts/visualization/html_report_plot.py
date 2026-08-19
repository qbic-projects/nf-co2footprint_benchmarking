"""
Create CI and memory optimization plots from co2footprint_data JSON files.

Mimics the CI plot and memory optimization plot from the nf-co2footprint HTML report,
using Plotly (JavaScript).

Usage:
    uv run python -m scripts.visualization.html_report_plot \\
        co2footprint_data_A.json co2footprint_data_B.json [output.png]
"""

import json
import os
import sys
from datetime import datetime, timezone
from typing import Any

import plotly.graph_objects as go
from plotly.subplots import make_subplots


def _parse_iso(s: str, shift: str = "+00:00") -> datetime:
    return datetime.fromisoformat(s.replace("Z", shift)).astimezone(timezone.utc)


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
        # Extract step-like CI records from session level
        raw_ci_records = sorted(
            [
                (
                    _parse_iso(time + ":00.000Z", "+02:00")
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

            # Calculate hypothetical energy
            memory_recommendation_gb = (max_process_peak_rss / (1000**3)) * 1.2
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


def _make_ci_energy_plot(data, ci_records):
    """
    Return CI and Energy traces for embedding in a subplot.

    Left y-axis:  Carbon intensity (g/kWh)  — step line
    Right y-axis: Energy (Wh)               — filled area + step line
    """
    ci_trace = go.Scatter(
        x=ci_records["time"],
        y=ci_records["ci"],
        line=dict(shape="hv", width=3, color="#0D6A8A"),
        mode="lines",
        name="Carbon intensity",
        hovertemplate="<b>Carbon intensity</b><br>%{y:.1f} g/kWh<extra></extra>",
        legendgroup="Ci-Energy",
    )
    energy_trace = go.Scatter(
        x=data["time"],
        y=data["energy"],
        name="Energy consumption",
        fill="tozeroy",
        fillcolor="rgba(244, 162, 31, 0.24)",
        line=dict(shape="hv", width=1.8, color="#F4A21F"),
        hovertemplate="<b>Energy</b><br>%{y:.4f} kWh<extra></extra>",
        legendgroup="Ci-Energy",
    )
    return ci_trace, energy_trace


def _make_memory_plot(data):
    """
    Return memory Allocated and Hypothetical traces for embedding in a subplot.

    y-axis: Memory Energy (Wh), range [0, tozero]
    """
    allocated_trace = go.Scatter(
        x=data["time"],
        y=data["allocated"],
        line=dict(shape="hv", width=3, color="#0D6A8A"),
        name="Allocated energy consumption",
        fill="tozeroy",
        fillcolor="rgba(13, 106, 138, 0.24)",
        hovertemplate="<b>Allocated energy consumption</b><br>Energy: %{y:.5f} Wh<extra></extra>",
        legendgroup="Memory",
    )
    hypothetical_trace = go.Scatter(
        x=data["time"],
        y=data["hypothetical"],
        line=dict(shape="hv", width=3, color="#E76F51"),
        name="Hypothetical energy consumption",
        fill="tozeroy",
        fillcolor="rgba(231, 111, 81, 0.24)",
        hovertemplate="<b>Hypothetical energy consumption</b><br>Energy: %{y:.5f} Wh<extra></extra>",
        legendgroup="Memory",
    )
    return allocated_trace, hypothetical_trace


def plot_combined_report(data_left, data_right, output_path=None):
    """
    Create 2x2 grid of CI and memory optimization plots using Plotly.

      Row 0 ─ CI plots (dual y-axis: CI left, energy right)
      Row 1 ─ Memory plots (single y-axis, allocated + hypothetical)

    Shared x-axis across all 4 cells.
    y-axes sync: both datasets share the same scale per row.
    """
    # --- Per-run data ---
    events_left, ci_records_left = _extract_events(data_left)
    events_right, ci_records_right = _extract_events(data_right)

    if not events_left or not events_right:
        raise ValueError(
            "Both JSON files must contain at least one valid run in hasPart[]."
        )

    # Colors matching HTML report palette
    ci_color = "#0D6A8A"
    energy_color = "#F4A21F"

    # ---- Build stepwise data for both datasets ----
    data_energy_left = _build_energy_stepwise_data(events_left)
    data_mem_left = _build_memory_stepwise_data(events_left)
    data_energy_right = _build_energy_stepwise_data(events_right)
    data_mem_right = _build_memory_stepwise_data(events_right)

    # ---- Extract data for y-axis sync ----
    ci_vals = ci_records_left["ci"] + ci_records_right["ci"]
    en_vals = data_energy_left["energy"] + data_energy_right["energy"]
    ci_hi = max(ci_vals)
    en_hi = max(en_vals)
    en_lo = min(en_vals)
    mem_vals = (
        data_mem_left["allocated"]
        + data_mem_left["hypothetical"]
        + data_mem_right["allocated"]
        + data_mem_right["hypothetical"]
    )
    mem_hi = max(mem_vals)
    pad = 0.08

    # ---- Create 2x2 subplots ----
    specs = [
        [{"secondary_y": True}, {"secondary_y": True}],
        [{"secondary_y": False}, {"secondary_y": False}],
    ]
    fig = make_subplots(
        rows=2,
        cols=2,
        shared_xaxes=True,
        shared_yaxes=True,
        horizontal_spacing=0.025,
        vertical_spacing=0.075,
        column_widths=[1.0, 0.9],
        row_heights=[1.0, 0.9],
        subplot_titles=[
            "CI & Energy — Standard",
            "CI & Energy — Optimized",
            "Memory Optimization — Standard",
            "Memory Optimization — Optimized",
        ],
        specs=specs,
    )

    # ---- Build traces from helper functions and add to subplots ----
    ci_traces_left, energy_traces_left = _make_ci_energy_plot(
        data_energy_left, ci_records_left
    )
    ci_traces_right, energy_traces_right = _make_ci_energy_plot(
        data_energy_right, ci_records_right
    )
    allocated_trace_left, hypothetical_trace_left = _make_memory_plot(data_mem_left)
    allocated_trace_right, hypothetical_trace_right = _make_memory_plot(data_mem_right)

    # Row 1: CI + Energy traces (row=1 in Plotly, secondary_y for energy)
    fig.add_trace(ci_traces_left, row=1, col=1)
    fig.add_trace(energy_traces_left, row=1, col=1, secondary_y=True)
    fig.add_trace(ci_traces_right, row=1, col=2)
    fig.add_trace(energy_traces_right, row=1, col=2, secondary_y=True)

    # Row 2: Memory traces (row=2 in Plotly)
    fig.add_trace(allocated_trace_left, row=2, col=1)
    fig.add_trace(hypothetical_trace_left, row=2, col=1)
    fig.add_trace(allocated_trace_right, row=2, col=2)
    fig.add_trace(hypothetical_trace_right, row=2, col=2)

    # Hide legends on right column
    fig.update_traces(showlegend=False, row=1, col=2)
    fig.update_traces(showlegend=False, row=2, col=2)

    # ---- Y-axis titles and ranges ----
    fig.update_yaxes(
        title=dict(text="Carbon intensity (g/kWh)", font=dict(color="#000000")),
        range=[0, ci_hi + (ci_hi - min(ci_vals)) * pad],
        rangemode="tozero",
        zeroline=True,
        showgrid=True,
        gridcolor="hsla(195, 83%, 30%, 0.12)",
        row=1,
    )

    fig.update_yaxes(
        title=dict(text="Energy (kWh)", font=dict(color="#000000")),
        range=[0, en_hi + (en_hi - en_lo) * pad],
        rangemode="tozero",
        side="right",
        showgrid=False,
        zeroline=True,
        secondary_y=True,
        row=1,
    )

    fig.update_yaxes(
        title=dict(text="Memory Energy (Wh)"),
        range=[0, mem_hi + (mem_hi - min(mem_vals)) * pad],
        rangemode="tozero",
        gridcolor="rgba(36,64,87,0.08)",
        zeroline=True,
        showgrid=True,
        row=2,
    )

    # Remove axis titles on inner side
    fig.update_yaxes(title=dict(text=""), secondary_y=True, row=1, col=1)
    fig.update_yaxes(title=dict(text=""), secondary_y=False, row=1, col=2)
    fig.update_yaxes(title=dict(text=""), row=2, col=2)

    # ---- Configure x-axis (shared vertically per column) ----
    fig.update_xaxes(
        range=[min(energy_traces_left.x), max(energy_traces_left.x)], col=1
    )
    fig.update_xaxes(
        range=[min(energy_traces_right.x), max(energy_traces_right.x)], col=2
    )
    fig.update_xaxes(
        type="date",
        tickformat="%H:%M",
        gridcolor="rgba(36,64,87,0.08)",
        zeroline=False,
        showline=False,
        showgrid=True,
        ticklabelstandoff=0,
    )

    # ---- Top-left legend (native Plotly legend) ----
    fig.update_layout(
        legend=dict(
            x=0.02,
            y=0.98,
            xanchor="left",
            yanchor="top",
            bgcolor="rgba(255,255,255,0.00)",
            bordercolor="rgba(0,0,0,0.00)",
            font=dict(size=16),
        ),
        legend_tracegroupgap=325,
    )

    # ---- Overall title (moved up) and layout ----
    fig.update_layout(
        height=720,
        width=1400,
        font=dict(size=14),
        margin=dict(l=10, r=0, t=20, b=0),
        plot_bgcolor="#FCFEFF",
        paper_bgcolor="#FFFFFF",
        template="simple_white",
    )

    # Sub-titles
    fig.update_annotations(font=dict(size=16, weight=700))

    # ---- Annotation labels (a)–(d) in top-left of each subplot ----
    y_1, y_2 = 1.04, 0.46
    x_1, x_2 = -0.01, 0.512
    annotation_font = dict(size=20, weight=800)
    fig.add_annotation(
        x=x_1,
        y=y_1,
        xref="paper",
        yref="paper",
        text="(a)",
        showarrow=False,
        font=annotation_font,
    )
    fig.add_annotation(
        x=x_2,
        y=y_1,
        xref="paper",
        yref="paper",
        text="(b)",
        showarrow=False,
        font=annotation_font,
    )
    fig.add_annotation(
        x=x_1,
        y=y_2,
        xref="paper",
        yref="paper",
        text="(c)",
        showarrow=False,
        font=annotation_font,
    )
    fig.add_annotation(
        x=x_2,
        y=y_2,
        xref="paper",
        yref="paper",
        text="(d)",
        showarrow=False,
        font=annotation_font,
    )

    if output_path:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        if output_path.endswith(".html"):
            fig.write_html(output_path)
            print(f"HTML saved to {output_path}")
        else:
            fig.write_image(output_path, scale=3, validate=True)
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
