"""
Create CI and memory optimization plots from co2footprint_data JSON files.

Mimics the CI plot and memory optimization plot from the nf-co2footprint HTML report,
using Plotly (JavaScript).

Usage:
    uv run python -m scripts.visualize.html_report_plot \\
        co2footprint_data_A.json co2footprint_data_B.json [output.png]
"""

import json
import os
import sys
from datetime import datetime, timezone
from typing import Any

import plotly.graph_objects as go
from plotly.subplots import make_subplots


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


def _make_ci_energy_plot(data, ci_color, en_color):
    """
    Create a CI + energy plot with dual y-axes using Plotly.

    Left y-axis:  Carbon intensity (g/kWh)  — step line
    Right y-axis: Energy (Wh)               — filled area + step line

    Returns a plotly graph_objects.Figure.
    """
    ci_trace = go.Scatter(
        x=data["time"],
        y=data["ci"],
        line=dict(shape="hv", width=3, color=ci_color),
        name="Carbon intensity",
        hovertemplate="<b>Carbon intensity</b><br>%{y:.1f} g/kWh<extra></extra>",
    )
    energy_trace = go.Scatter(
        x=data["time"],
        y=data["energy"],
        name="Energy consumption",
        fill="tozeroy",
        yaxis="y2",
        fillcolor="rgba(244, 162, 31, 0.24)",
        line=dict(shape="hv", width=1.8, color=en_color),
        hovertemplate="<b>Energy</b><br>%{y:.4f} kWh<extra></extra>",
    )
    fig = go.Figure(data=[ci_trace, energy_trace])
    fig.update_layout(
        title=dict(text="Carbon intensity & energy over time"),
        template="simple_white",
        height=320,
        margin=dict(l=140, r=100, t=40, b=60),
        plot_bgcolor="#FCFEFF",
        paper_bgcolor="#FFFFFF",
        legend=dict(
            x=0.99, y=0.99, xanchor="right", yanchor="top",
            bgcolor="rgba(255,255,255,0.80)",
            bordercolor="rgba(36,64,87,0.20)",
            borderwidth=1,
        ),
        yaxis=dict(
            title=dict(text="Carbon intensity (g/kWh)", font=dict(color="#000000")),
            rangemode="tozero",
            zeroline=True,
            gridcolor="hsla(195, 83%, 30%, 0.12)",
        ),
        yaxis2=dict(
            title=dict(text="Energy (kWh)", font=dict(color="#000000")),
            rangemode="tozero",
            overlaying="y",
            side="right",
            automargin=True,
            showgrid=False,
            zeroline=False,
        ),
        hovermode="x unified",
        hoverlabel=dict(
            bgcolor="rgba(28, 48, 66, 0.92)",
            bordercolor="rgba(28, 48, 66, 0.0)",
            font=dict(size=12, color="#FFFFFF"),
            align="left",
        ),
    )
    fig.update_xaxes(
        type="date",
        gridcolor="rgba(36,64,87,0.08)",
        zeroline=False,
        showline=False,
        ticklabelstandoff=10,
    )
    return fig


def _make_memory_plot(data, allocated_color, hypothetical_color):
    """
    Create a memory optimization plot with Plotly.

    y-axis: Memory Energy (Wh)
    - Allocated: step line (filled)
    - Hypothetical: step line (filled)

    Returns a plotly graph_objects.Figure.
    """
    allocated_trace = go.Scatter(
        x=data["time"],
        y=data["allocated"],
        line=dict(shape="hv", width=3, color="#0D6A8A"),
        name="Allocated energy consumption",
        fill="tozeroy",
        fillcolor="rgba(13, 106, 138, 0.24)",
        hovertemplate="<b>Allocated energy consumption</b><br>Energy: %{y:.5f} Wh<extra></extra>",
    )
    hypothetical_trace = go.Scatter(
        x=data["time"],
        y=data["hypothetical"],
        line=dict(shape="hv", width=3, color="#E76F51"),
        name="Hypothetical energy consumption",
        fill="tozeroy",
        fillcolor="rgba(231, 111, 81, 0.24)",
        hovertemplate="<b>Hypothetical energy consumption</b><br>Energy: %{y:.5f} Wh<extra></extra>",
    )
    fig = go.Figure(data=[allocated_trace, hypothetical_trace])
    fig.update_layout(
        title=dict(text="Memory optimization"),
        template="simple_white",
        height=320,
        margin=dict(l=140, r=100, t=40, b=60),
        plot_bgcolor="#FCFEFF",
        paper_bgcolor="#FFFFFF",
        yaxis=dict(
            title=dict(text="Memory Energy (Wh)"),
            rangemode="tozero",
        ),
        legend=dict(
            x=0.99, y=0.99, xanchor="right", yanchor="top",
            bgcolor="rgba(255,255,255,0.80)",
            bordercolor="rgba(36,64,87,0.20)",
            borderwidth=1,
        ),
        showlegend=True,
        hovermode="closest",
        hoverlabel=dict(
            bgcolor="rgba(28, 48, 66, 0.92)",
            bordercolor="rgba(28, 48, 66, 0.0)",
            font=dict(size=12, color="#FFFFFF"),
            align="left",
        ),
    )
    fig.update_xaxes(
        type="date",
        gridcolor="rgba(36,64,87,0.08)",
        zeroline=False,
        showline=False,
    )
    return fig


def plot_combined_report(data_left, data_right, output_path=None):
    """
    Create 2x2 grid of CI and memory optimization plots using Plotly.

      Row 0 ─ CI plots (dual y-axis: CI left, energy right)
      Row 1 ─ Memory plots (single y-axis, allocated + hypothetical)

    Shared x-axis across all 4 cells.
    y-axes sync: both datasets share the same scale per row.
    """
    # --- Workflow-level metadata ---
    wf_ci_left = float(_find(data_left, "carbon_intensity") or 0)
    wf_ci_right = float(_find(data_right, "carbon_intensity") or 0)

    # --- Per-run data ---
    events_left = _extract_events(data_left)
    events_right = _extract_events(data_right)

    if not events_left or not events_right:
        raise ValueError("Both JSON files must contain at least one valid run in hasPart[].")

    # Colors matching HTML report palette
    ci_color = "#0D6A8A"
    energy_color = "#F4A21F"
    hypo_color = "#E76F51"

    # ---- Build stepwise data for both datasets ----
    data_left_ci = _build_ci_stepwise_data(events_left, wf_ci_left)
    data_left_mem = _build_memory_stepwise_data(events_left)
    data_right_ci = _build_ci_stepwise_data(events_right, wf_ci_right)
    data_right_mem = _build_memory_stepwise_data(events_right)

    # ---- Extract data for y-axis sync ----
    ci_vals = data_left_ci["ci"] + data_right_ci["ci"]
    en_vals = data_left_ci["energy"] + data_right_ci["energy"]
    ci_hi = max(ci_vals)
    en_hi = max(en_vals)
    en_lo = min(en_vals)
    mem_vals = data_left_mem["allocated"] + data_left_mem["hypothetical"] + \
               data_right_mem["allocated"] + data_right_mem["hypothetical"]
    mem_hi = max(mem_vals)
    pad = 0.08

    # ---- Create 2x2 subplots ----
    # The specs arg tells Plotly which subplots use secondary_y
    # Row 0: both cols use secondary_y for dual y-axis
    # Row 1: both cols do NOT use secondary_y (memory plots)
    specs = [
        [{"secondary_y": True}, {"secondary_y": True}],
        [{"secondary_y": False}, {"secondary_y": False}],
    ]
    sub = make_subplots(
        rows=2, cols=2,
        shared_xaxes=True,
        vertical_spacing=0.12,
        row_heights=[1.0, 0.85],
        subplot_titles=[
            "CI & Energy — Dataset A",
            "CI & Energy — Dataset B",
            "Memory Optimization — Dataset A",
            "Memory Optimization — Dataset B",
        ],
        specs=specs,
    )

    # ---- Helper to add CI+Energy traces to a subplot with dual y-axis ----
    def add_ci_energy(scatter_x, scatter_ci, scatter_energy, row, col):
        """Add CI (yaxis) and Energy (overlaying yaxis) traces to a subplot."""
        sub.add_trace(go.Scatter(
            x=scatter_x, y=scatter_ci,
            line=dict(shape="hv", width=3, color="#0D6A8A"),
            name="Carbon intensity",
            hovertemplate="<b>Carbon intensity</b><br>%{y:.1f} g/kWh<extra></extra>",
        ), row=row, col=col)
        sub.add_trace(go.Scatter(
            x=scatter_x, y=scatter_energy,
            fill="tozeroy", fillcolor="rgba(244, 162, 31, 0.24)",
            line=dict(shape="hv", width=1.8, color="#F4A21F"),
            name="Energy consumption", yaxis="y2",
            hovertemplate="<b>Energy</b><br>%{y:.4f} kWh<extra></extra>",
        ), row=row, col=col, secondary_y=True)

    # ---- Helper to add memory traces ----
    def add_memory(scatter_x, scatter_alloc, scatter_hypo, row, col):
        """Add Allocated and Hypothetical traces to a subplot."""
        sub.add_trace(go.Scatter(
            x=scatter_x, y=scatter_alloc,
            fill="tozeroy", fillcolor="rgba(13, 106, 138, 0.24)",
            line=dict(shape="hv", width=3, color="#0D6A8A"),
            name="Allocated energy consumption",
            hovertemplate="<b>Allocated energy consumption</b><br>Energy: %{y:.5f} Wh<extra></extra>",
        ), row=row, col=col)
        sub.add_trace(go.Scatter(
            x=scatter_x, y=scatter_hypo,
            fill="tozeroy", fillcolor="rgba(231, 111, 81, 0.24)",
            line=dict(shape="hv", width=3, color="#E76F51"),
            name="Hypothetical energy consumption",
            hovertemplate="<b>Hypothetical energy consumption</b><br>Energy: %{y:.5f} Wh<extra></extra>",
        ), row=row, col=col)

    # ---- Row 0: CI plots (dual y-axis: CI right, Energy overlaying at right) ----
    add_ci_energy(
        data_left_ci["time"], data_left_ci["ci"], data_left_ci["energy"],
        row=1, col=1,
    )
    add_ci_energy(
        data_right_ci["time"], data_right_ci["ci"], data_right_ci["energy"],
        row=1, col=2,
    )

    # Row 0 primary y-axis: CI (left) — both columns
    sub.update_yaxes(
        title=dict(text="Carbon intensity (g/kWh)", font=dict(color="#000000")),
        rangemode="tozero",
        zeroline=True,
        gridcolor="hsla(195, 83%, 30%, 0.12)",
        row=1,
    )
    # Row 0 secondary y-axis: Energy (right) — both columns
    sub.update_yaxes(
        title=dict(text="Energy (kWh)", font=dict(color="#000000")),
        rangemode="tozero",
        overlaying="y",
        side="right",
        automargin=True,
        showgrid=False,
        zeroline=False,
        visible=True,
        secondary_y=True,
        row=1,
    )

    # Row 1: Memory plots (no secondary y)
    add_memory(
        data_left_mem["time"], data_left_mem["allocated"], data_left_mem["hypothetical"],
        row=2, col=1,
    )
    add_memory(
        data_right_mem["time"], data_right_mem["allocated"], data_right_mem["hypothetical"],
        row=2, col=2,
    )

    # Row 1 primary y-axis: Memory Energy (left) — both columns
    sub.update_yaxes(
        title=dict(text="Memory Energy (Wh)"),
        rangemode="tozero",
        gridcolor="rgba(36,64,87,0.08)",
        row=2,
    )

    # Apply y-axis range sync
    sub.update_yaxes(
        range=[0, ci_hi + (ci_hi - min(ci_vals)) * pad],
        row=1,
    )
    sub.update_yaxes(
        range=[0, en_hi + (en_hi - en_lo) * pad],
        overlaying="y",
        side="right",
        secondary_y=True,
        row=1,
    )
    sub.update_yaxes(
        range=[0, mem_hi + (mem_hi - min(mem_vals)) * pad],
        row=2,
    )

    # ---- Configure x-axis (shared vertically per column) ----
    sub.update_xaxes(
        type="date",
        tickformat="%Y-%m-%d %H:%M",
        gridcolor="rgba(36,64,87,0.08)",
        zeroline=False,
        showline=False,
        ticklabelstandoff=10,
    )

    # ---- Title and overall layout ----
    sub.update_layout(
        title={
            "text": "CI & Memory Optimization — Comparison",
            "y": 0.96,
            "x": 0.5,
            "xanchor": "center",
            "yanchor": "top",
            "font": {"size": 14, "weight": "bold"},
        },
        height=720,
        width=1400,
        margin=dict(l=140, r=100, t=40, b=60),
        plot_bgcolor="#FCFEFF",
        paper_bgcolor="#FFFFFF",
        template="simple_white",
    )

    if output_path:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        if output_path.endswith(".html"):
            sub.write_html(output_path)
            print(f"HTML saved to {output_path}")
        else:
            sub.write_image(output_path, scale=2)
            print(f"Figure saved to {output_path}")

    return sub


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