import json
import os
import re
from itertools import product
from pathlib import Path

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.transforms import blended_transform_factory

rc_params = {
    "font.size": 14,
    "axes.titlesize": 16,
    "axes.labelsize": 16,
    "axes.titleweight": "normal",
    "xtick.labelsize": 14,
    "ytick.labelsize": 14,
    "legend.fontsize": 12,
    "legend.title_fontsize": 13,
    "legend.frameon": False,
    # Paper-style chrome: white background, open box (no top/right spine),
    # thin axes, light horizontal-only gridlines, muted (not pure black) ink.
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.edgecolor": "0.25",
    "axes.linewidth": 0.9,
    "axes.grid": True,
    "axes.grid.axis": "y",
    "axes.axisbelow": True,
    "grid.color": "0.88",
    "grid.linewidth": 0.7,
    "xtick.direction": "out",
    "ytick.direction": "out",
    "xtick.major.size": 3.5,
    "ytick.major.size": 3.5,
    "xtick.color": "0.25",
    "ytick.color": "0.25",
    "text.color": "0.15",
    "axes.labelcolor": "0.15",
    # Embed fonts as real text (not outlines) in PDF/PS output, per journal
    # figure requirements (e.g. GigaScience) for vector figures.
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
}
sns.set_theme(style="white", palette="Set2", color_codes=True, rc=rc_params)

# ── Unified color palette ─────────────────────────────────────────────────────
# Okabe & Ito (2008) colorblind-safe qualitative palette -- an established,
# widely-cited reference set rather than a custom pick. Yellow (#F0E442) is
# dropped (too light for a white chart background) and black is dropped (used
# elsewhere for ink/text), leaving 6 hues; validated all-pairs (not just
# adjacent) CVD-safe as a full set, so any subset/relabeling below is safe
# too. Named here and referenced everywhere (not re-typed as hex) so reused
# colors can't silently drift out of sync.
_BLUE       = "#0072B2"
_SKY_BLUE   = "#56B4E9"
_GREEN      = "#009E73"
_ORANGE     = "#E69F00"
_VERMILLION = "#D55E00"
_PINK       = "#CC79A7"

METHOD_COLOR = {
    "RAPL":                  _BLUE,
    "Wattmeter":             _SKY_BLUE,
    "Plugin (post-run TDP)": _GREEN,
    "Plugin session":        _ORANGE,
}

CPU_COLOR     = _PINK  # unused: plot_resource_profile (the only reader) isn't called from either notebook
MEM_COLOR     = "#22C4B5"  # unused: plot_resource_profile (the only reader) isn't called from either notebook
IO_COLOR      = _SKY_BLUE
PLUGIN_COLOR  = METHOD_COLOR["Plugin (post-run TDP)"]
SESSION_COLOR = METHOD_COLOR["Plugin session"]

MODEL_COLOR = {
    "TDP":                          METHOD_COLOR["Plugin (post-run TDP)"],
    "Linear fit (realistic K)":     IO_COLOR,
    "Ichnos (baseline)":            "#6C329F",  # unused: never read for an active plot's color
    "Ichnos (min-max)":             "#22C4B5",  # unused: never read for an active plot's color
    "Ichnos (linear)":              _BLUE,  # plotted as "Linear fit" in plot_power_model_curves
}

# Used in percentage-error plots (reference = what you compare against).
# Unused: plot_parallel_percentage_errors (the only reader) isn't called
# from either notebook.
REF_PALETTE = {
    "Wattmeter (workflow)": "#8791A0",
    "Wattmeter (total)":    METHOD_COLOR["Wattmeter"],
}

PIPELINE_PALETTE = {
    "detaxizer":   _BLUE,
    "taxprofiler": _PINK,
    "rnaseq":      _GREEN,
    "demo":        _ORANGE,
}

PIPELINE_MARKERS = {
    "detaxizer":  "o",
    "taxprofiler": "D",
    "rnaseq":     "X",
    "demo":       "*",
}

PIPELINE_ORDER = ["detaxizer", "taxprofiler", "rnaseq"]

MACHINE_PALETTE = {
    "Ramses":   METHOD_COLOR["RAPL"],
    "Firefly":  METHOD_COLOR["Plugin (post-run TDP)"],
}

# Idle-attribution-convention bar charts (plot_idle_attribution_explainer):
# dynamic/workflow segment colors, and the per-convention idle color keyed
# by attribution method. Deliberately NOT tied to METHOD_COLOR/CPU_COLOR/
# PLUGIN_COLOR/IO_COLOR (unlike everywhere else in this file) -- kept at
# their original pre-Okabe-Ito values because this specific plot's colors
# were preferred as-is.
DYNAMIC_COLOR   = "#2A78D6"
WORKFLOW_COLOR  = "#0A7520"
IDLE_ATTRIBUTION_COLORS = {"ichnos": "#CA2356", "alloc": "#EB6834", "usage": "#D268B2"}

# ── Shared figure constants ───────────────────────────────────────────────────
FIGURE_DPI            = 300
BAR_WIDTH             = 0.35
PANEL_LABEL_FONTSIZE  = 13
PANEL_LABEL_WEIGHT    = "bold"


# ── Shared save / panel-label helpers ─────────────────────────────────────────

def _save_fig(fig: plt.Figure, filename: str, save_dir: str, dpi: int = FIGURE_DPI) -> None:
    """Create save_dir if needed and write fig to {save_dir}/{filename}.pdf."""
    os.makedirs(save_dir, exist_ok=True)
    fig.savefig(os.path.join(save_dir, f"{filename}.pdf"), dpi=dpi, bbox_inches="tight")


def _panel_label(ax, label: str, fontsize: int = PANEL_LABEL_FONTSIZE,
                  dx: float = -0.12, dy: float = 1.05) -> None:
    """Draw a bold "(a)"/"(b)"-style panel label just outside ax's top-left corner."""
    ax.text(dx, dy, label, transform=ax.transAxes,
             fontsize=fontsize, fontweight=PANEL_LABEL_WEIGHT, va="bottom", ha="left")


# ── Stacked-bar helpers ───────────────────────────────────────────────────────

def _draw_stacked_bars(ax, df, x_col, x_vals, bar_groups):
    """Draw grouped stacked bars with scatter points for individual observations.

    bar_groups: list of dicts with keys:
        label:    str
        color:    str
        segments: list of (col, alpha, hatch) stacked bottom-to-top
    """
    n_g = len(bar_groups)
    group_w = 0.72
    bar_w = group_w / n_g
    offsets = np.linspace(-group_w / 2 + bar_w / 2, group_w / 2 - bar_w / 2, n_g)
    x = np.arange(len(x_vals))

    for i, group in enumerate(bar_groups):
        label    = group["label"]
        color    = group["color"]
        segments = group["segments"]

        for j, xval in enumerate(x_vals):
            pdf  = df[df[x_col].astype(str) == str(xval)]
            xpos = x[j] + offsets[i]

            running_bottom = 0.0
            total_vals     = None
            first          = True

            for col, alpha, hatch in segments:
                if col not in pdf.columns or pdf[col].isna().all():
                    continue
                seg_mean = pdf[col].mean()
                ax.bar(xpos, seg_mean, width=bar_w, facecolor=color, alpha=alpha,
                       hatch=hatch, edgecolor="white", linewidth=0.4, bottom=running_bottom,
                       label=label if (j == 0 and first) else "_nolegend_")
                running_bottom += seg_mean
                first = False
                total_vals = pdf[col].fillna(0) if total_vals is None else total_vals + pdf[col].fillna(0)

            if total_vals is not None:
                ax.scatter([xpos] * len(total_vals), total_vals,
                           color="0.15", s=20, alpha=0.7, zorder=3, linewidths=0)
    return x


# ── Energy component plots ────────────────────────────────────────────────────

def plot_energy_components(
    acc: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    separate_pipelines: list[str] = ["rnaseq"],
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
    proportional: bool = False,
) -> plt.Figure:
    """
    Stacked bar chart of RAPL/Wattmeter (workflow + baseline) and Plugin (CPU + memory)
    per pipeline, one panel per machine. Pipelines in `separate_pipelines` get their own
    panel(s) at the right with an independent y-axis; the remaining pipelines share y-axis
    across machines.
    """
    machines = sorted(acc["machine"].unique())

    has_session  = "Session_CPU[Wh]" in acc.columns and acc["Session_CPU[Wh]"].notna().any()
    has_rapl_mem = "RAPL_memory_workflow[Wh]" in acc.columns and acc["RAPL_memory_workflow[Wh]"].notna().any()

    plugin_label   = "nf-co2footprint" if proportional else "Plugin workflow"
    idle_pkg_label = "  idle (pkg_prop)" if proportional else "  idle (pkg)"
    idle_ram_label = "  idle (ram_prop)" if proportional else "  idle (ram)"
    idle_label     = "  idle (prop)" if proportional else "  idle"

    # Uniform alpha applied to every fill (workflow, idle, CPU/memory alike)
    # so relative contrast between segments is unchanged, just less/more
    # transparent overall.
    ALPHA_SCALE = 0.95
    a = lambda x: x * ALPHA_SCALE

    def _rapl_segments(mdf):
        if has_rapl_mem and "RAPL_memory_workflow[Wh]" in mdf.columns and mdf["RAPL_memory_workflow[Wh]"].notna().any():
            return [
                ("RAPL_CPU_workflow[Wh]",    a(1.00), None),
                ("RAPL_CPU_baseline[Wh]",    a(0.30), None),
                ("RAPL_memory_workflow[Wh]", a(1.00), "////"),
                ("RAPL_memory_baseline[Wh]", a(0.30), "////"),
            ]
        return [
            ("RAPL_workflow[Wh]", a(1.00), None),
            ("RAPL_baseline[Wh]", a(0.30), None),
        ]

    def _bar_groups(mdf):
        groups = [
            {"label": "RAPL",           "color": METHOD_COLOR["RAPL"],      "segments": _rapl_segments(mdf)},
            {"label": "Wattmeter",      "color": METHOD_COLOR["Wattmeter"], "segments": [
                ("Wattmeter_workflow[Wh]", a(1.00), None),
                ("Wattmeter_baseline[Wh]", a(0.30), None),
            ]},
            {"label": plugin_label, "color": PLUGIN_COLOR, "segments": [
                ("Plugin_CPU[Wh]",    a(0.85), None),
                ("Plugin_memory[Wh]", a(0.85), "////"),
            ]},
        ]
        if has_session:
            groups.append({"label": "Plugin session", "color": SESSION_COLOR, "segments": [
                ("Session_CPU[Wh]",    a(0.85), None),
                ("Session_memory[Wh]", a(0.85), "////"),
            ]})
        return groups

    # Build panel list: (machine, pipelines, shared_y)
    shared_pipes = [p for p in pipeline_order if p not in separate_pipelines]
    panels = [(m, shared_pipes, True) for m in machines]
    for m in machines:
        mdf = acc[acc["machine"] == m]
        sep = [p for p in separate_pipelines if p in mdf["pipeline"].astype(str).values]
        if sep:
            panels.append((m, sep, False))

    n_panels = len(panels)
    fig, axes = plt.subplots(1, n_panels, figsize=(5 * n_panels, 5), sharey=False)
    if n_panels == 1:
        axes = [axes]

    # Link y-axes of shared panels
    shared_axes = [ax for ax, (_, _, shared) in zip(axes, panels) if shared]
    for ax in shared_axes[1:]:
        ax.sharey(shared_axes[0])

    for ax, (machine, pipelines, _) in zip(axes, panels):
        mdf = acc[acc["machine"] == machine]
        pipes = [p for p in pipelines if p in mdf["pipeline"].astype(str).values]
        x = _draw_stacked_bars(ax, mdf, "pipeline", pipes, _bar_groups(mdf))
        ax.set_xticks(x)
        xticklabels = [f"nf-core/{p}" for p in pipes] if proportional else pipes
        ax.set_xticklabels(xticklabels)
        ax.set_ylabel("Energy [Wh]", fontsize=12)
        ax.tick_params(axis="y")
        label = machine.capitalize()
        if any(p in separate_pipelines for p in pipes):
            label += f" ({', '.join(pipes)})"
        ax.set_title(label, fontsize=14)

    # Legend inside the last (rightmost) subplot
    _H = lambda lbl: mpatches.Patch(facecolor="none", edgecolor="none", label=lbl)
    def _patch(fc, alpha, lbl, hatch=None):
        return mpatches.Patch(facecolor=fc, alpha=alpha, edgecolor="white",
                              linewidth=0.4, hatch=hatch, label=lbl)
    handles = [_H("RAPL")]
    if has_rapl_mem:
        handles += [
            _patch(METHOD_COLOR["RAPL"], a(1.00), "  pkg"),
            _patch(METHOD_COLOR["RAPL"], a(1.00), "  ram", hatch="////"),
            _patch(METHOD_COLOR["RAPL"], a(0.30), idle_pkg_label),
            _patch(METHOD_COLOR["RAPL"], a(0.30), idle_ram_label, hatch="////"),
        ]
    else:
        handles += [
            _patch(METHOD_COLOR["RAPL"], a(1.00), "  workflow"),
            _patch(METHOD_COLOR["RAPL"], a(0.30), "  idle baseline"),
        ]
    handles += [
        _H("Wattmeter"),
        _patch(METHOD_COLOR["Wattmeter"], a(1.00), "  workflow"),
        _patch(METHOD_COLOR["Wattmeter"], a(0.30), idle_label),
        _H(plugin_label),
        _patch(PLUGIN_COLOR, a(0.85), "  CPU"),
        _patch(PLUGIN_COLOR, a(0.85), "  memory", hatch="////"),
    ]
    if has_session:
        handles += [
            _H("Plugin session"),
            _patch(SESSION_COLOR, a(0.85), "  CPU"),
            _patch(SESSION_COLOR, a(0.85), "  memory", hatch="////"),
        ]
    bold_labels = {"RAPL", "Wattmeter", plugin_label, "Plugin session"}
    leg = axes[0].legend(handles=handles, title="Method / component",
                          loc="upper left",
                          handlelength=1.5, fontsize=10)
    for text in leg.get_texts():
        if text.get_text() in bold_labels:
            text.set_fontweight("bold")

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        _save_fig(fig, "energy_components", save_dir)

    return fig


MACHINE_CORES = {
    "ramses": 64,
    "firefly": 12,
}

MACHINE_MEMORY_GB = {
    "ramses": 128,
    "firefly": 128,
}


def plot_energy_components_proportional(
    acc: pd.DataFrame,
    trace_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    separate_pipelines: list[str] = ["rnaseq"],
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Like plot_energy_components, but CPU idle is scaled by
    mean(cpus_concurrent) / total_logical_cores and memory idle is scaled
    by mean(memory_concurrent) / total_memory per (machine, pipeline).
    """
    cpu_baseline_cols = [
        "RAPL_baseline[Wh]", "RAPL_CPU_baseline[Wh]",
        "Wattmeter_baseline[Wh]",
    ]
    mem_baseline_cols = [
        "RAPL_memory_baseline[Wh]",
    ]

    fracs = (
        trace_df.groupby(["machine", "pipeline"], observed=True)
        .agg(cpu_concurrent=("cpus_concurrent", "mean"),
             mem_concurrent=("memory_concurrent[GB]", "mean"))
        .reset_index()
    )
    fracs["cpu_scale"] = fracs["cpu_concurrent"] / fracs["machine"].map(MACHINE_CORES)
    fracs["mem_scale"] = fracs["mem_concurrent"] / fracs["machine"].map(MACHINE_MEMORY_GB)

    scaled = acc.merge(
        fracs[["machine", "pipeline", "cpu_scale", "mem_scale"]],
        on=["machine", "pipeline"],
        how="left",
    ).copy()
    for col in cpu_baseline_cols:
        if col in scaled.columns:
            scaled[col] = scaled[col] * scaled["cpu_scale"]
    for col in mem_baseline_cols:
        if col in scaled.columns:
            scaled[col] = scaled[col] * scaled["mem_scale"]

    session_cols = [c for c in scaled.columns if c.startswith("Session")]
    scaled = scaled.drop(columns=session_cols)

    return plot_energy_components(
        scaled,
        pipeline_order=pipeline_order,
        separate_pipelines=separate_pipelines,
        title=title,
        save=save,
        save_dir=save_dir,
        proportional=True,
    )


def plot_idle_attribution_explainer(
    model_acc: pd.DataFrame,
    runs: dict,
    version: dict,
    pipeline_order: list[str] = PIPELINE_ORDER,
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    fit_method: str = "linear",
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    One row per machine, one column per pipeline. Each panel compares, for four
    model/idle-attribution combinations, a paired "Est." (model) vs. "RAPL"
    (true) stacked bar: dynamic/workflow energy at the bottom, idle on top.

    `fit_method` selects which Ichnos+ calibration fit supplies the shared
    slope/intercept for the first three groups: "linear" (unconstrained
    regression through all calibration points) or "minmax" (straight line
    through just the idle and full-load calibration points).

    - Ichnos+ (full active-time): Ichnos+'s own raw (non-idle-adjusted) fit
      for the dynamic term; idle = intercept x full wall-clock run
      duration, matching Ichnos+'s exclusive-machine-ownership convention.
    - nf-co2footprint (full active-time): identical dynamic/idle terms to
      the Ichnos+ group above, just relabeled — shown side by side to make
      the point explicit that if the plugin attributed idle the same way
      Ichnos+ does (full idle over the full run duration, rather than
      scaled by allocated/measured concurrency), it would reproduce
      Ichnos+'s numbers exactly.
    - nf-co2footprint (allocated cores): the same Ichnos+ fit for the
      dynamic term, but idle = intercept x mean *allocated* concurrent cores
      / machine cores — the plugin's actual idle-attribution convention.
    - TDP (measured usage): the plugin's own TDP model (tdp_per_core x
      measured cores, no fitted intercept — so no idle is added on the
      estimate side at all); compared against RAPL-pkg-prop, i.e. RAPL idle
      scaled by mean *measured* concurrent cores / machine cores.
    """
    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"
    if fit_method not in ("linear", "minmax"):
        raise ValueError(f"fit_method must be 'linear' or 'minmax', got {fit_method!r}")
    ichnos_model_name = {"linear": "Ichnos (linear)", "minmax": "Ichnos (min-max)"}[fit_method]
    fit_label = {"linear": "linear fit", "minmax": "min-max"}[fit_method]

    model_acc = model_acc.copy()
    model_acc["pipeline"] = model_acc["pipeline"].astype(str)
    model_acc["model"] = model_acc["model"].astype(str)

    machines = sorted(runs.keys())
    pipelines_by_machine = {}
    rows_data = {}

    for machine in machines:
        threads = MACHINE_CORES[machine]
        _, ts_avg = _load_ts_points(machine, threads, ts_dir)
        xs = ts_avg["n_cores"].values.astype(float)
        ys = ts_avg["total_power_mean"].values.astype(float)
        if fit_method == "minmax":
            min_watts = float(ys[xs == 0][0]) if 0 in xs else float(ys.min())
            max_watts = float(ys[xs == threads][0]) if threads in xs else float(ys.max())
            a_per_core, b_raw = (max_watts - min_watts) / threads, min_watts
        else:
            a_raw, b_raw = np.polyfit(xs / threads, ys, 1)
            a_per_core = a_raw / threads

        trace_frames, rapl_frames = [], []
        for run_name in runs[machine]:
            pt = base_dir / machine / version[machine] / run_name / "summaries" / "summary_execution_trace_runs.tsv"
            pr = base_dir / machine / version[machine] / run_name / "summaries" / "summary_rapl_runs.tsv"
            if pt.exists():
                trace_frames.append(pd.read_csv(pt, sep="\t"))
            if pr.exists():
                rapl_frames.append(pd.read_csv(pr, sep="\t"))
        trace = pd.concat(trace_frames, ignore_index=True)
        trace = trace[trace["pipeline"] != "demo"]
        rapl = pd.concat(rapl_frames, ignore_index=True)
        rapl = rapl[rapl["pipeline"] != "demo"]

        trace_g = trace.groupby("pipeline", observed=True).agg(
            cpu_usage_time=("cpu_usage_time[CPUh]", "mean"),
            cpu_time=("cpu_time[CPUh]", "mean"),
            cpus_concurrent=("cpus_concurrent", "mean"),
            cpu_usage_concurrent=("cpu_usage_concurrent[CPUs]", "mean"),
        )
        rapl_g = rapl.groupby("pipeline", observed=True).agg(
            rapl_workflow=("energy_consumption[Wh]", "mean"),
            rapl_total=("total_energy_consumption[Wh]", "mean"),
        )

        pipes = [p for p in pipeline_order if p in trace_g.index]
        pipelines_by_machine[machine] = pipes

        for pipeline in pipes:
            dynamic_Wh = a_per_core * trace_g.loc[pipeline, "cpu_usage_time"]
            idle_alloc_Wh = (b_raw / threads) * trace_g.loc[pipeline, "cpu_time"]
            idle_usage_Wh = (b_raw / threads) * trace_g.loc[pipeline, "cpu_usage_time"]

            rapl_total = rapl_g.loc[pipeline, "rapl_total"]
            rapl_workflow = rapl_g.loc[pipeline, "rapl_workflow"]
            rapl_idle = rapl_total - rapl_workflow
            alloc_scale = trace_g.loc[pipeline, "cpus_concurrent"] / threads
            usage_scale = trace_g.loc[pipeline, "cpu_usage_concurrent"] / threads

            ichnos_actual = model_acc[
                (model_acc["model"] == ichnos_model_name)
                & (model_acc["pipeline"] == pipeline)
                & (model_acc["machine"] == machine)
            ]["Plugin_CPU[Wh]"].mean()
            idle_full_ichnos = ichnos_actual - dynamic_Wh

            tdp_dynamic_Wh = model_acc[
                (model_acc["model"] == "TDP")
                & (model_acc["pipeline"] == pipeline)
                & (model_acc["machine"] == machine)
            ]["Plugin_CPU[Wh]"].mean()

            rows_data[(machine, pipeline)] = dict(
                dynamic_Wh=dynamic_Wh,
                idle_full_ichnos=idle_full_ichnos,
                idle_alloc=idle_alloc_Wh,
                idle_usage=idle_usage_Wh,
                tdp_dynamic_Wh=tdp_dynamic_Wh,
                rapl_workflow=rapl_workflow,
                rapl_idle_full=rapl_idle,
                rapl_idle_alloc=rapl_idle * alloc_scale,
                rapl_idle_usage=rapl_idle * usage_scale,
            )

    n_cols = max(len(p) for p in pipelines_by_machine.values())
    fig, axes = plt.subplots(len(machines), n_cols, figsize=(7.0 * n_cols, 5.5 * len(machines)), squeeze=False)

    IDLE_COLORS = IDLE_ATTRIBUTION_COLORS
    groups = [
        (f"Ichnos+ ({fit_label})\n(full active-time)", "dynamic_Wh", "idle_full_ichnos", "rapl_idle_full", "ichnos"),
        (f"nf-co2footprint ({fit_label})\n(full active-time)", "dynamic_Wh", "idle_full_ichnos", "rapl_idle_full", "ichnos"),
        (f"nf-co2footprint ({fit_label})\n(allocated cores)", "dynamic_Wh", "idle_alloc", "rapl_idle_alloc", "alloc"),
        ("nf-co2footprint (TDP)\n(measured usage)", "tdp_dynamic_Wh", None, "rapl_idle_usage", "usage"),
    ]
    bar_w = BAR_WIDTH

    for mi, machine in enumerate(machines):
        pipes = pipelines_by_machine[machine]
        for ci in range(n_cols):
            ax = axes[mi][ci]
            if ci >= len(pipes):
                ax.axis("off")
                continue
            pipeline = pipes[ci]
            row = rows_data[(machine, pipeline)]

            xticks, xlabels = [], []
            for gi, (label, dynamic_col, idle_col, rapl_idle_col, key) in enumerate(groups):
                color = IDLE_COLORS[key]
                base = gi * 2.4
                x_est, x_rapl = base, base + bar_w * 1.9

                dyn = row[dynamic_col]
                idle = row[idle_col] if idle_col is not None else 0.0
                # TDP has no fitted intercept, so any idle actually present in the
                # measured power is folded into this single estimate and cannot be
                # separated out — same blue as the dynamic segment, hatched to flag
                # that it is not a clean dynamic-only value (avoids reusing the gray
                # used for "+ Idle (model)", which would be misleading here).
                dyn_hatch = "xx" if idle_col is None else None
                ax.bar(x_est, dyn, color=DYNAMIC_COLOR, width=bar_w, hatch=dyn_hatch,
                       label="Dynamic (model)" if (mi == 0 and ci == 0 and gi == 0) else "_nolegend_")
                if idle_col is not None:
                    ax.bar(x_est, idle, bottom=dyn, color=color, width=bar_w, alpha=0.85)
                ax.annotate(f"{dyn + idle:.0f}", xy=(x_est, dyn + idle), xytext=(0, 3),
                            textcoords="offset points", ha="center", fontsize=8.5, fontweight="bold")

                rwf = row["rapl_workflow"]
                ridle = row[rapl_idle_col]
                ax.bar(x_rapl, rwf, color=WORKFLOW_COLOR, width=bar_w, alpha=0.5,
                       label="RAPL workflow (true)" if (mi == 0 and ci == 0 and gi == 0) else "_nolegend_")
                ax.bar(x_rapl, ridle, bottom=rwf, color=color, width=bar_w, alpha=0.35, hatch="//",
                       label="RAPL idle, scaled (true)" if (mi == 0 and ci == 0 and gi == 0) else "_nolegend_")
                ax.annotate(f"{rwf + ridle:.0f}", xy=(x_rapl, rwf + ridle), xytext=(0, 3),
                            textcoords="offset points", ha="center", fontsize=8.5, fontweight="bold")

                # Error of the model estimate relative to its own true RAPL reference.
                err_pct = 100 * ((dyn + idle) - (rwf + ridle)) / (rwf + ridle)
                top = max(dyn + idle, rwf + ridle)
                ax.annotate(f"{err_pct:+.0f}%", xy=((x_est + x_rapl) / 2, top), xytext=(0, 16),
                            textcoords="offset points", ha="center", fontsize=9, fontweight="bold",
                            color=color, bbox=dict(boxstyle="round,pad=0.15", facecolor="white",
                                                    edgecolor=color, linewidth=0.8))

                xticks += [x_est, x_rapl]
                xlabels += ["Est.", "RAPL"]
                ax.annotate(label, xy=((x_est + x_rapl) / 2, 0), xytext=(0, -46),
                            textcoords="offset points", ha="center", fontsize=8.5)

            ax.set_xticks(xticks)
            ax.set_xticklabels(xlabels, fontsize=10)
            ax.tick_params(axis="x", pad=12)
            ax.set_title(f"nf-core/{pipeline}", fontsize=14)
            if ci == 0:
                ax.set_ylabel("CPU energy [Wh]", fontsize=12)
            ax.set_ylim(top=ax.get_ylim()[1] * 1.22)
            ax.margins(x=0.08)

        # Same y-scale across all pipeline panels within this machine's row.
        row_axes = [axes[mi][ci] for ci in range(len(pipelines_by_machine[machine]))]
        row_top = max(ax.get_ylim()[1] for ax in row_axes)
        for ax in row_axes:
            ax.set_ylim(top=row_top)

        row_label = "(a)" if mi == 0 else "(b)" if mi == 1 else f"({chr(ord('a') + mi)})"
        _panel_label(row_axes[0], row_label)

    # Column-major legend fill: ordering here as [col0 top-to-bottom, col1 top-to-bottom]
    # puts each "+ Idle" swatch directly beside the base color it stacks onto.
    handles = [
        mpatches.Patch(color=DYNAMIC_COLOR, label="Dynamic energy (model estimate from fitted power curve)"),
        mpatches.Patch(color="0.4", alpha=0.85, label="+ Idle energy (model estimate, added on top)"),
        mpatches.Patch(color=WORKFLOW_COLOR, alpha=0.5, label="RAPL workflow energy (measured, non-idle)"),
        mpatches.Patch(color="0.4", alpha=0.35, hatch="//", label="+ Idle energy (RAPL-measured, scaled to comparison)"),
        mpatches.Patch(facecolor="white", edgecolor="0.3",
                        label="Δ% = error of Est. total relative to its own RAPL total"),
    ]
    fig.legend(handles=handles, loc="upper right", bbox_to_anchor=(0.98, 0.90), ncol=1, fontsize=10, borderaxespad=1.0)
    fig.tight_layout()

    if save:
        suffix = "" if fit_method == "linear" else f"_{fit_method}"
        _save_fig(fig, f"idle_attribution_explainer{suffix}", save_dir)

    return fig


# ── Power model curve plots ───────────────────────────────────────────────────

def _parse_model(expr_str: str):
    """Return a callable f(x) from '{coreUsage -> ...}' strings."""
    inner = re.search(r"->\s*(.+)\}", expr_str).group(1).strip()
    inner = inner.replace("coreUsage", "x")
    return lambda x, _e=inner: eval(_e, {"x": x, "__builtins__": {}}, {"x": x})


def _load_ts_points(machine: str, threads: int, ts_dir: Path) -> tuple:
    """Load and average CPUStress turbostress readings across 3 iterations."""
    frames = []
    for i in range(1, 4):
        path = ts_dir / f"ts-{machine}-{i}.csv"
        if not path.exists():
            continue
        df = pd.read_csv(path)
        cpu = df[df["test"] == "CPUStress"][["load", "PkgWatt"]].copy()
        cpu = cpu[cpu["load"] < 100]
        maximize = df[df["test"] == "maximize"][["load", "PkgWatt"]].copy()
        maximize = maximize[maximize["load"] == 100]
        frames.append(pd.concat([cpu, maximize], ignore_index=True))
    if not frames:
        return pd.DataFrame(), pd.DataFrame()
    all_runs = pd.concat(frames)
    all_runs["run"] = np.repeat(np.arange(1, len(frames) + 1), len(frames[0]))
    all_runs["total_power"] = all_runs["PkgWatt"]
    all_runs["n_cores"] = all_runs["load"] / 100 * threads
    avg = all_runs.groupby("load").agg(
        n_cores=("n_cores", "first"),
        total_power_mean=("total_power", "mean"),
    ).reset_index()
    return all_runs, avg


def plot_dram_power_curve(
    machine: str = "firefly",
    ts_dir: Path | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Turbostat DRAM power (RAMWatt) vs. CPU load, averaged across the 3
    CPUStress calibration runs for one machine — supports the claim that DRAM
    power draw is largely load-independent above light utilization.
    """
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    frames = []
    for i in range(1, 4):
        path = ts_dir / f"ts-{machine}-{i}.csv"
        if not path.exists():
            continue
        df = pd.read_csv(path)
        frames.append(df[df["test"] == "CPUStress"][["load", "RAMWatt"]])
    all_runs = pd.concat(frames, ignore_index=True)
    avg = all_runs.groupby("load")["RAMWatt"].agg(["mean", "std"]).reset_index()

    fig, ax = plt.subplots(figsize=(5, 4))
    ax.errorbar(avg["load"], avg["mean"], yerr=avg["std"], marker="o", capsize=3, color=_BLUE)
    ax.set_xlabel("CPU load [%]")
    ax.set_ylabel("DRAM power [W]")
    ax.set_ylim(bottom=0)
    fig.tight_layout()

    if save:
        _save_fig(fig, f"{machine}_dram_power_curve", save_dir)

    return fig


def plot_power_model_curves(
    version: str = "4.1",
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    parallel_cpus: dict | None = None,
    title: str | None | bool = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Line plots of CPU power model curves (TDP, linear fit, optional realistic-K
    variant) overlaid on turbostress measurements, one panel per machine.
    Includes a proportional-idle-adjusted turbostress spline.
    """
    from scipy.interpolate import CubicSpline

    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    machine_configs = {
        m: base_dir / m / "machine_config.json"
        for m in ["firefly", "ramses"]
    }
    machines = [m for m, p in machine_configs.items() if p.exists()]

    ichnos_nodes_path = Path("assets") / "node_config_ichnos.json"
    ichnos_nodes = json.loads(ichnos_nodes_path.read_text()) if ichnos_nodes_path.exists() else {}

    fig, axes = plt.subplots(1, len(machines), figsize=(7 * len(machines), 4.5), sharey=False)
    if len(machines) == 1:
        axes = [axes]

    for ax, machine in zip(axes, machines):
        cfg = json.loads(machine_configs[machine].read_text())
        tdp = cfg["tdp_per_core"]
        threads = cfg["logical_cores"]
        n_cores = np.linspace(0, threads, 300)
        core_frac = n_cores / threads

        # TDP: model(1.0) x N_active (TDP has no intercept, so this is exact).
        models = {
            "TDP": lambda x, t=tdp, th=threads: t * x * th,
        }
        # Optional: fit calibrated against the active-core-count sweep (weighted toward
        # the K values real tasks actually use), rather than all-64-cores-co-loaded duty cycle.
        if "cpu_power_model_linear_realistic" in cfg:
            realistic_fn = _parse_model(cfg["cpu_power_model_linear_realistic"])
            models["Linear fit (realistic K)"] = lambda x, fn=realistic_fn, th=threads: fn(x) * th

        load_pct = core_frac * 100

        ts_runs, ts_avg = _load_ts_points(machine, threads, ts_dir)
        if not ts_runs.empty:
            ax.scatter(ts_runs["load"], ts_runs["total_power"],
                       color="0.5", s=20, alpha=0.4, zorder=2, label="_nolegend_")
            ax.plot(ts_avg["load"], ts_avg["total_power_mean"],
                    color="0.2", linewidth=1.5, linestyle=":", marker="o",
                    markersize=5, zorder=3, label="Turbostress (avg)")

            # Proportional-idle adjustment: idle power (at 0 active cores) is
            # redistributed across the load range rather than counted in full
            # at every load level, so the spline is fit to ys_prop, not the
            # raw total_power_mean plotted just above.
            xs = ts_avg["n_cores"].values.astype(float)
            ys = ts_avg["total_power_mean"].values.astype(float)
            idle_W = float(ys[xs == 0][0]) if 0 in xs else float(ys.min())
            ys_prop = ys - idle_W + idle_W * (xs / threads)
            spline_prop = CubicSpline(xs, ys_prop, extrapolate=True)
            ax.plot(load_pct, np.clip(spline_prop(n_cores), 0, None),
                    color=_PINK, linewidth=2,
                    label="Turbostress spline (prop. idle)")

        for model_name, fn in models.items():
            ax.plot(load_pct, fn(core_frac), label=model_name,
                    color=MODEL_COLOR[model_name], linewidth=2)

        if machine in ichnos_nodes:
            nc = ichnos_nodes[machine]
            gov = nc["default"]
            coeff, inter = gov["linear"]
            ax.plot(load_pct, coeff * load_pct + inter, label="Linear fit",
                    color=MODEL_COLOR["Ichnos (linear)"], linewidth=2)

        ax.set_xlabel("Machine utilization [%]")
        ax.set_ylabel("CPU power [W]")
        ax.set_title(machine.capitalize())
        ax.set_xlim(0, 100)
        if ax == axes[0]:
            ax.legend(title="Model / data")

        if parallel_cpus and machine in parallel_cpus:
            for n_inst, mean_cpus in parallel_cpus[machine].items():
                mean_pct = mean_cpus / threads * 100
                ax.axvline(mean_pct, color="gray", linestyle="--", linewidth=0.8, alpha=0.6)
                ax.annotate(f"{n_inst}×", xy=(mean_pct, ax.get_ylim()[1] * 0.95),
                            fontsize=10, fontweight="bold", ha="center", color="0.3")

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        _save_fig(fig, "cpu_power_model_curves", save_dir)

    return fig


# ── Resource requirements plot ────────────────────────────────────────────────

def plot_resource_requirements(
    trace_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Three-panel summary of resource requirements per pipeline and machine.

    Panel 1 – CPU-time: allocated (cpu_time) and used (cpu_usage_time) as paired bars.
    Panel 2 – Memory-time: allocated (mem_time) and used (peak_rss_time) as paired bars.
    Panel 3 – Total I/O [GB] (log scale).

    Bars show the mean across replicates; dots show individual replicates.
    """
    import matplotlib.colors as mc

    def _lighten(hex_color, amount=0.45):
        r, g, b = mc.to_rgb(hex_color)
        return (r + (1 - r) * amount, g + (1 - g) * amount, b + (1 - b) * amount)

    machines = sorted(trace_df["machine"].unique())
    machine_colors = {m: MACHINE_PALETTE.get(m.capitalize(), "#999999") for m in machines}
    pipelines = [p for p in pipeline_order if p in trace_df["pipeline"].unique()]

    df = trace_df[trace_df["pipeline"].isin(pipelines)].copy()
    df["io[GB]"] = df["read[GB]"] + df["write[GB]"]

    # Palette: full color = allocated, lighter = used
    paired_palette = {}
    for m, c in machine_colors.items():
        paired_palette[f"{m} allocated"] = c
        paired_palette[f"{m} used"]      = _lighten(c)
    hue_order_paired = [f"{m} {v}" for m in sorted(machines) for v in ["allocated", "used"]]

    panels = [
        ("cpu_time[CPUh]",   "cpu_usage_time[CPUh]", "CPU-time [CPU·h]",   False),
        ("mem_time[GBh]",    "peak_rss_time[GBh]",   "Memory-time [GB·h]", False),
        (None,               "io[GB]",               "Total I/O [GB]",     True),
    ]

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.5))

    for ax, (alloc_col, used_col, ylabel, log_scale) in zip(axes, panels):
        if alloc_col is not None:
            long = pd.concat([
                df[["pipeline", "machine", alloc_col]].rename(columns={alloc_col: "value"}).assign(variant="allocated"),
                df[["pipeline", "machine", used_col]].rename(columns={used_col:   "value"}).assign(variant="used"),
            ])
            long["hue_key"] = long["machine"] + " " + long["variant"]
            sns.barplot(data=long, x="pipeline", y="value", hue="hue_key",
                        palette=paired_palette, hue_order=hue_order_paired,
                        order=pipelines, ax=ax, dodge=True, errorbar=None, alpha=0.85)
            sns.stripplot(data=long, x="pipeline", y="value", hue="hue_key",
                          palette=paired_palette, hue_order=hue_order_paired,
                          order=pipelines, ax=ax, dodge=True, size=4, alpha=0.85,
                          legend=False, edgecolor="white", linewidth=0.3)
        else:
            sns.barplot(data=df, x="pipeline", y=used_col, hue="machine",
                        palette=machine_colors, order=pipelines, ax=ax,
                        dodge=True, errorbar=None, alpha=0.85)
            sns.stripplot(data=df, x="pipeline", y=used_col, hue="machine",
                          palette=machine_colors, order=pipelines, ax=ax,
                          dodge=True, size=5, alpha=0.85, legend=False,
                          edgecolor="white", linewidth=0.3)

        ax.set_xlabel("")
        ax.set_ylabel(ylabel)
        ax.set_xticks(range(len(pipelines)))
        ax.set_xticklabels([f"nf-core/{p}" for p in pipelines], rotation=20, ha="right")
        if log_scale:
            ax.set_yscale("log")
        if ax is not axes[0]:
            ax.get_legend().remove()
        else:
            ax.legend(title="Machine · type", )

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        _save_fig(fig, "resource_requirements", save_dir)

    return fig


def plot_resource_radar(
    trace_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Radar / spider plot of resource profiles per pipeline and machine.

    One radar per machine (side by side). Each pipeline is a polygon.
    Five axes: Requested CPUs, CPU usage [CPUs], Requested memory [GB],
    Peak RSS [GB], Total I/O [GB]. Each axis is normalised independently
    to [0, 1]; actual values are annotated at the 50% and 100% gridlines
    along each spoke so the true scale is visible.
    """
    pipelines = [p for p in pipeline_order if p in trace_df["pipeline"].unique()]
    machines  = sorted(trace_df["machine"].unique())

    df = trace_df[trace_df["pipeline"].isin(pipelines)].copy()
    df["io[GB]"] = df["read[GB]"] + df["write[GB]"]

    metrics = [
        ("cpu_time[CPUh]",       "CPU-time\n[CPU·h]"),
        ("cpu_usage_time[CPUh]", "CPU usage-\ntime [CPU·h]"),
        ("mem_time[GBh]",        "Memory-time\n[GB·h]"),
        ("peak_rss_time[GBh]",   "Peak RSS-\ntime [GB·h]"),
        ("io[GB]",               "Total\nI/O [GB]"),
    ]
    metric_cols   = [c for c, _ in metrics]
    metric_labels = [l for _, l in metrics]
    n_metrics = len(metrics)

    # Per-axis max: max of per-(machine, pipeline) means
    axis_max = df.groupby(["machine", "pipeline"])[metric_cols].mean().max()

    angles = np.linspace(0, 2 * np.pi, n_metrics, endpoint=False).tolist()
    angles += angles[:1]

    pipeline_colors = [PIPELINE_PALETTE.get(p, "#999999") for p in pipelines]

    def _fmt(v):
        return f"{v:.0f}" if v >= 10 else f"{v:.1f}"

    fig, axes = plt.subplots(
        1, len(machines),
        figsize=(7 * len(machines), 6),
        subplot_kw={"polar": True},
    )
    if len(machines) == 1:
        axes = [axes]

    for ax, machine in zip(axes, machines):
        mdf = df[df["machine"] == machine].groupby("pipeline")[metric_cols].mean()

        for pipe, color in zip(pipelines, pipeline_colors):
            if pipe not in mdf.index:
                continue
            vals = (mdf.loc[pipe] / axis_max).tolist()
            vals += vals[:1]
            ax.plot(angles, vals, color=color, linewidth=2, label=pipe)
            ax.fill(angles, vals, color=color, alpha=0.15)

        ax.set_xticks(angles[:-1])
        ax.set_xticklabels(metric_labels, size=10)
        ax.set_ylim(0, 1.0)
        ax.set_yticks([0.25, 0.5, 0.75, 1.0])
        ax.set_yticklabels([])
        # Push axis labels away from the outer ring so annotations fit between
        ax.tick_params(axis="x", pad=28)

        # Annotate actual values just outside each gridline ring along each spoke
        for i, (col, _) in enumerate(metrics):
            angle = angles[i]
            for r in [0.5, 1.0]:
                actual = r * axis_max[col]
                ax.text(
                    angle, r + 0.04, _fmt(actual),
                    ha="center", va="bottom",
                    size=7, color="dimgrey",
                    clip_on=False,
                )

        ax.set_title(machine.capitalize(), pad=20)
        ax.legend(loc="upper right", bbox_to_anchor=(1.4, 1.15), title="Pipeline")

    fig.suptitle("Resource profile per pipeline (per-axis normalisation)", y=1.02)
    fig.tight_layout()

    if save:
        _save_fig(fig, "resource_radar", save_dir)

    return fig


# ── Resource profile (within-pipeline component balance) ─────────────────────

def plot_resource_profile(
    trace_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Grouped bar chart showing the relative balance of CPU-time, memory-time,
    and I/O within each pipeline.

    Two-step normalisation:
      1. Each metric is normalised by its global max (makes units dimensionless).
      2. Each pipeline is normalised by its own max across the three metrics,
         so every pipeline's tallest bar = 1. This reveals the within-pipeline
         shape regardless of absolute scale.

    Metrics used:
        cpu_usage_time[CPUh]  — actual CPU work (%cpu/100 × realtime)
        mem_time[GBh]         — requested memory × realtime
        io[GB]                — read_bytes + write_bytes (total I/O)
    """
    machines  = sorted(trace_df["machine"].unique())
    pipelines = [p for p in pipeline_order if p in trace_df["pipeline"].unique()]

    df = trace_df[trace_df["pipeline"].isin(pipelines)].copy()
    df["io[GB]"] = df["read[GB]"] + df["write[GB]"]

    components = [
        ("cpu_usage_time[CPUh]", "CPU usage-time\n[CPU·h]", CPU_COLOR),
        ("mem_time[GBh]",        "Memory-time\n[GB·h]",     MEM_COLOR),
        ("io[GB]",               "I/O\n[GB]",               IO_COLOR),
    ]
    cols = [c for c, _, _ in components]

    # Per-(machine, pipeline) mean across replicates
    means = df.groupby(["machine", "pipeline"])[cols].mean()

    # Step 1: normalise globally so units are dimensionless
    global_max = means.max()
    norm = means / global_max

    # Step 2: normalise per pipeline by its own max across the 3 metrics
    norm = norm.div(norm.max(axis=1), axis=0)

    n_pipes = len(pipelines)
    n_comp  = len(components)
    bar_w   = 0.22
    offsets = np.linspace(-(n_comp - 1) / 2 * bar_w, (n_comp - 1) / 2 * bar_w, n_comp)
    x       = np.arange(n_pipes)

    fig, axes = plt.subplots(1, len(machines), figsize=(5 * len(machines), 4.5),
                             sharey=True)
    if len(machines) == 1:
        axes = [axes]

    for ax, machine in zip(axes, machines):
        machine_pipes = [p for p in pipelines if (machine, p) in norm.index]
        xm = np.arange(len(machine_pipes))
        for i, (col, label, color) in enumerate(components):
            vals = [norm.loc[(machine, p), col] for p in machine_pipes]
            ax.bar(xm + offsets[i], vals, width=bar_w, color=color,
                   alpha=0.85, label=label, edgecolor="white", linewidth=0.4)

        ax.set_xticks(xm)
        ax.set_xticklabels(machine_pipes, rotation=0, ha="center")
        ax.set_ylabel("Relative resource demand\n(1 = pipeline's own peak component)")
        ax.set_ylim(0, 1.05)
        ax.set_title(machine.capitalize())
        ax.legend(title="Resource type")

    fig.suptitle(
        "Resource profile per pipeline\n"
        "(each metric normalised to global max — bar height shows relative demand)"
    )
    fig.tight_layout()

    if save:
        _save_fig(fig, "resource_profile", save_dir)
    return fig


# ── Parallelism visualisations ───────────────────────────────────────────────

def _concurrent_profile(task_df: pd.DataFrame, col: str = "cpus", n_bins: int = 200):
    """Concurrent resource usage over normalised time for one pipeline replicate."""
    t0, t1 = task_df["start"].min(), task_df["complete"].max()
    if t1 <= t0:
        return np.linspace(0, 1, n_bins), np.zeros(n_bins)
    events = pd.concat([
        pd.DataFrame({"t": task_df["start"],    "d":  task_df[col]}),
        pd.DataFrame({"t": task_df["complete"], "d": -task_df[col]}),
    ]).sort_values("t").reset_index(drop=True)
    events["v"] = events["d"].cumsum()
    norm_t = np.linspace(0, 1, n_bins)
    abs_t  = t0 + norm_t * (t1 - t0)
    ev_t, ev_v = events["t"].values, events["v"].values
    vals = np.array([ev_v[max(0, np.searchsorted(ev_t, t, side="right") - 1)] for t in abs_t])
    return norm_t, vals


def _exact_time_weighted_mean(task_df: pd.DataFrame, col: str) -> float:
    """Exact time-weighted mean of `col` for one replicate (event-driven, not binned)."""
    events = pd.concat([
        pd.DataFrame({"t": task_df["start"],    "d":  task_df[col]}),
        pd.DataFrame({"t": task_df["complete"], "d": -task_df[col]}),
    ]).sort_values("t").reset_index(drop=True)
    events["v"] = events["d"].cumsum()
    events["dt"] = events["t"].shift(-1) - events["t"]
    events = events.dropna(subset=["dt"])
    total_t = task_df["complete"].max() - task_df["start"].min()
    return float((events["v"] * events["dt"]).sum() / total_t)


def plot_parallelism_timeline(
    raw_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    col: str = "cpus",
    scale: float = 1.0,
    ylabel: str | None = None,
    annotate_means: bool = False,
    show_range: bool = True,
    shared_y: bool = False,
    shared_legend: bool = False,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Concurrent resource usage over normalised pipeline time.

    One subplot per pipeline. Mean across replicates as a solid line;
    min–max band across replicates shaded (optional). One line per machine.

    Parameters
    ----------
    col            : column in raw_df to sweep (e.g. "cpus", "memory")
    scale          : divide raw values by this factor before plotting
                     (e.g. 1e9 to convert bytes → GB)
    ylabel         : y-axis label; defaults to "Concurrent {col}"
    annotate_means : if True, draw a dashed guide line and label the
                      overall mean value for each machine's curve
    show_range     : if False, omit the min–max band across replicates
    shared_y       : if True, all subplots use the same y-axis scale
    shared_legend  : if True, show one legend for the whole figure instead
                      of one per subplot
    """
    pipelines = [p for p in pipeline_order if p in raw_df["pipeline"].unique()]
    machines  = sorted(raw_df["machine"].unique())
    machine_palette = {m: MACHINE_PALETTE.get(m.capitalize(), "#999999") for m in machines}

    df = raw_df.copy()
    if scale != 1.0:
        df = df.copy()
        df[col] = df[col] / scale

    fig, axes = plt.subplots(1, len(pipelines), figsize=(5 * len(pipelines), 4), sharey=shared_y)
    if len(pipelines) == 1:
        axes = [axes]

    for ax, pipeline in zip(axes, pipelines):
        for m_idx, machine in enumerate(machines):
            sub = df[(df["pipeline"] == pipeline) & (df["machine"] == machine)]
            if sub.empty:
                continue
            profiles = np.array([
                _concurrent_profile(sub[sub["replicate"] == r], col)[1]
                for r in sub["replicate"].unique()
            ])
            norm_t = np.linspace(0, 1, profiles.shape[1])
            color  = machine_palette[machine]
            ax.plot(norm_t, profiles.mean(axis=0), color=color, linewidth=2,
                    label=machine.capitalize())
            if show_range:
                ax.fill_between(norm_t, profiles.min(axis=0), profiles.max(axis=0),
                                color=color, alpha=0.15)
            if annotate_means:
                mean_val = profiles.mean()
                ax.axhline(mean_val, color=color, linestyle=":", linewidth=1, alpha=0.7)
                # Stacked in the corner (not at the data y-position) so labels
                # don't collide when means fall close together, e.g. under shared_y.
                ax.annotate(
                    f"{machine.capitalize()}: {mean_val:.1f}",
                    xy=(0.98, 0.95 - 0.08 * m_idx), xycoords="axes fraction",
                    color=color, fontsize=9, fontweight="bold", va="top", ha="right",
                    bbox=dict(boxstyle="round,pad=0.15", facecolor="white", edgecolor="none", alpha=0.75),
                )
        ax.set_xlabel("Normalised time")
        ax.set_ylabel(ylabel or f"Concurrent {col}")
        ax.set_title(f"nf-core/{pipeline}")
        if not shared_legend:
            # Mean labels are stacked in the upper-right corner; keep the legend
            # out of their way.
            ax.legend(title="Machine", loc="upper left" if annotate_means else "best")

    stat_desc = "mean ± range across replicates" if show_range else "mean across replicates"
    fig.suptitle(f"Concurrent {col} over pipeline runtime ({stat_desc})")
    if shared_legend:
        handles, labels = axes[0].get_legend_handles_labels()
        fig.legend(handles, labels, title="Machine", loc="center left", bbox_to_anchor=(1.0, 0.5))
        fig.tight_layout(rect=(0, 0, 0.92, 1))
    else:
        fig.tight_layout()
    if save:
        _save_fig(fig, f"parallelism_timeline_{col}", save_dir)
    return fig


def plot_concurrent_cpu_power(
    raw_df: pd.DataFrame,
    version: str = "4.1",
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    pipeline_order: list[str] = PIPELINE_ORDER,
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Concurrent CPU power draw over normalised pipeline time.

    At each time step, the concurrent CPU core usage (sweep-line over %cpu/100)
    is mapped through the TDP model (dashed) and a cubic spline fitted exactly
    through the turbostress calibration points (solid) to estimate total CPU
    package power [W]. The spline interpolates between measured load levels;
    values outside the measured range are linearly extrapolated.

    One subplot per pipeline, one line-style per model, one colour per machine.
    """
    from scipy.interpolate import CubicSpline

    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    machines  = sorted(raw_df["machine"].unique())
    pipelines = [p for p in pipeline_order if p in raw_df["pipeline"].unique()]

    cfg_by_machine = {}
    for m in machines:
        p = base_dir / m / "machine_config.json"
        if p.exists():
            cfg_by_machine[m] = json.loads(p.read_text())

    # Build cubic spline per machine from turbostress averages
    spline_by_machine = {}
    for m, cfg in cfg_by_machine.items():
        _, ts_avg = _load_ts_points(m, cfg["logical_cores"], ts_dir)
        if not ts_avg.empty:
            xs = ts_avg["n_cores"].values.astype(float)
            ys = ts_avg["total_power_mean"].values.astype(float)
            spline_by_machine[m] = CubicSpline(xs, ys, extrapolate=True)

    fig, axes = plt.subplots(1, len(pipelines), figsize=(5.5 * len(pipelines), 4.5), sharey=False)
    if len(pipelines) == 1:
        axes = [axes]

    for ax, pipeline in zip(axes, pipelines):
        for machine in machines:
            cfg = cfg_by_machine.get(machine)
            if cfg is None:
                continue
            threads = cfg["logical_cores"]
            tdp     = cfg["tdp_per_core"]
            spline  = spline_by_machine.get(machine)
            color   = MACHINE_PALETTE.get(machine.capitalize(), "#999999")

            mdf = raw_df[(raw_df["machine"] == machine) &
                         (raw_df["pipeline"] == pipeline)].copy()
            mdf["cpu_cores_used"] = mdf[r"%cpu"] / 100
            if mdf.empty:
                continue

            profiles_tdp, profiles_fit = [], []
            for _, rep in mdf.groupby("replicate"):
                norm_t, cores = _concurrent_profile(rep, col="cpu_cores_used")
                profiles_tdp.append(tdp * cores)
                if spline is not None:
                    profiles_fit.append(np.clip(spline(cores), 0, None))
                else:
                    profiles_fit.append(tdp * cores)

            norm_t   = np.linspace(0, 1, len(profiles_tdp[0]))
            mean_tdp = np.mean(profiles_tdp, axis=0)
            mean_fit = np.mean(profiles_fit, axis=0)

            ax.plot(norm_t, mean_tdp, color=color, linewidth=1.8, linestyle="--",
                    label=f"{machine.capitalize()} TDP")
            ax.plot(norm_t, mean_fit, color=color, linewidth=1.8, linestyle="-",
                    label=f"{machine.capitalize()} Turbostress spline")
            if len(profiles_tdp) > 1:
                ax.fill_between(norm_t,
                                np.min(profiles_tdp, axis=0),
                                np.max(profiles_tdp, axis=0),
                                color=color, alpha=0.08)

        ax.set_xlabel("Normalised time")
        ax.set_ylabel("Estimated CPU power [W]")
        ax.set_title(pipeline)
        ax.legend(title="Machine · model")

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        _save_fig(fig, "concurrent_cpu_power", save_dir)
    return fig


def plot_cpus_and_power_timeline(
    raw_df: pd.DataFrame,
    machine: str | list[str],
    version: str = "4.1",
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    pipeline_order: list[str] = PIPELINE_ORDER,
    title: str | None = None,
    label: str | None = None,
    show_power: bool = True,
    annotate_mean: bool = False,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    One row per machine, one column per pipeline (all machines in one figure
    when `machine` is a list). Left axis always shows concurrent CPUs. Right
    axis (optional, show_power) shows estimated CPU power with proportional
    idle attribution (spline adjusted to remove unattributed idle).

    Parameters
    ----------
    machine       : a single machine name, or a list to combine into one figure
    show_power    : if False, omit the power axis/spline and only plot CPU usage
    annotate_mean : if True, draw a dotted guide line and label the overall
                     mean CPU usage in each subplot
    label         : panel label for the single-machine case; ignored (rows are
                     auto-labelled "(a)", "(b)", ...) when machine is a list
    """
    from scipy.interpolate import CubicSpline

    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    machines = [machine] if isinstance(machine, str) else list(machine)

    # Per-machine setup + pass 1 (profiles, y-limits), kept independent per
    # row since Ramses/Firefly have very different core counts and power draw.
    per_machine = {}
    pipelines_by_machine = {}
    for m in machines:
        mdf_all = raw_df[raw_df["machine"] == m]
        pipelines = [p for p in pipeline_order if p in mdf_all["pipeline"].unique()]
        pipelines_by_machine[m] = pipelines

        cfg_path = base_dir / m / "machine_config.json"
        if not cfg_path.exists():
            continue
        cfg = json.loads(cfg_path.read_text())
        threads = cfg["logical_cores"]
        tdp = cfg["tdp_per_core"]

        spline = None
        if show_power:
            _, ts_avg = _load_ts_points(m, threads, ts_dir)
            if not ts_avg.empty:
                xs = ts_avg["n_cores"].values.astype(float)
                ys = ts_avg["total_power_mean"].values.astype(float)
                idle_W = float(ys[xs == 0][0]) if 0 in xs else float(ys.min())
                ys_prop = ys - idle_W + idle_W * (xs / threads)
                spline = CubicSpline(xs, ys_prop, extrapolate=True)

        color = MACHINE_PALETTE.get(m.capitalize(), "#999999")

        all_data = {}
        global_cpu_max, global_pow_max = 0.0, 0.0
        for pipeline in pipelines:
            pdf = mdf_all[mdf_all["pipeline"] == pipeline].copy()
            pdf["cpu_cores_used"] = pdf[r"%cpu"] / 100
            if pdf.empty:
                continue
            cpu_profiles, spline_profiles, exact_means = [], [], []
            for _, rep in pdf.groupby("replicate"):
                norm_t, cores = _concurrent_profile(rep, col="cpu_cores_used")
                cpu_profiles.append(cores)
                exact_means.append(_exact_time_weighted_mean(rep, "cpu_cores_used"))
                if spline is not None:
                    spline_profiles.append(np.clip(spline(cores), 0, None))
            all_data[pipeline] = (cpu_profiles, spline_profiles, exact_means)
            global_cpu_max = max(global_cpu_max, max(np.max(p) for p in cpu_profiles))
            if spline_profiles:
                global_pow_max = max(global_pow_max, max(np.max(p) for p in spline_profiles))

        per_machine[m] = dict(tdp=tdp, color=color, all_data=all_data,
                               global_cpu_max=global_cpu_max, global_pow_max=global_pow_max)

    n_rows = len(machines)
    n_cols = max((len(p) for p in pipelines_by_machine.values()), default=0)
    if n_cols == 0:
        return plt.figure()

    # Pass 2: plot with per-row (per-machine) shared scales
    fig, axes = plt.subplots(n_rows, n_cols, figsize=(5 * n_cols, 5 * n_rows),
                             sharex=True, squeeze=False)

    cpu_label = "CPUs used" if not show_power else "CPUs used / nf-co2footprint estimate [W]"

    for row, m in enumerate(machines):
        pipelines = pipelines_by_machine.get(m, [])
        info = per_machine.get(m)

        for col in range(n_cols):
            ax_cpu = axes[row][col]
            if info is None or col >= len(pipelines):
                ax_cpu.axis("off")
                continue
            pipeline = pipelines[col]
            ax_pow = ax_cpu.twinx() if show_power else None

            if pipeline not in info["all_data"]:
                continue
            cpu_profiles, spline_profiles, exact_means = info["all_data"][pipeline]
            color, tdp = info["color"], info["tdp"]

            norm_t = np.linspace(0, 1, len(cpu_profiles[0]))
            mean_cpus = np.mean(cpu_profiles, axis=0)

            ax_cpu.plot(norm_t, mean_cpus, color=color, linewidth=2, label=cpu_label)
            ax_cpu.fill_between(norm_t, np.min(cpu_profiles, axis=0),
                                np.max(cpu_profiles, axis=0), color=color, alpha=0.12)

            if annotate_mean:
                overall_mean = float(np.mean(exact_means))
                ax_cpu.axhline(overall_mean, color=color, linestyle="--", linewidth=1, alpha=0.6)
                ax_cpu.annotate(
                    f"{overall_mean:.1f}", xy=(1.01, overall_mean), xycoords=("axes fraction", "data"),
                    fontsize=9, color=color, fontweight="bold", va="center",
                )

            if show_power and spline_profiles:
                ax_pow.plot(norm_t, np.mean(spline_profiles, axis=0), color=_PINK,
                            linewidth=1.5, linestyle="-", label="Turbostress spline (prop. idle) [W]")

            ax_cpu.set_ylim(0, info["global_cpu_max"] * 1.1)
            if show_power:
                ax_pow.set_ylim(0, info["global_cpu_max"] * 1.1 * tdp)
                ax_pow.grid(False)

            ax_cpu.set_axisbelow(True)

            ax_cpu.set_title(f"nf-core/{pipeline}")
            if col == 0:
                ax_cpu.set_ylabel("Concurrent CPUs" if show_power else "Concurrent CPU usage [cores]")
            else:
                ax_cpu.tick_params(axis="y", left=False, labelleft=False)
            if show_power:
                if col == n_cols - 1:
                    ax_pow.set_ylabel("Estimated power [W]")
                else:
                    ax_pow.tick_params(axis="y", right=False, labelright=False)
            if row == n_rows - 1:
                ax_cpu.set_xlabel("Normalised time")

            if row == 0 and col == 0 and show_power:
                lines_cpu, labels_cpu = ax_cpu.get_legend_handles_labels()
                lines_pow, labels_pow = ax_pow.get_legend_handles_labels()
                ax_cpu.legend(lines_cpu + lines_pow, labels_cpu + labels_pow,
                              loc="upper right", fontsize=10)

        row_label = label if (n_rows == 1 and label is not None) else f"({chr(ord('a') + row)})"
        _panel_label(axes[row][0], row_label, dy=1.08)

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        suffix = "_".join(machines)
        fname = f"cpus_and_power_timeline_{suffix}" if show_power else f"cpu_usage_timeline_{suffix}"
        _save_fig(fig, fname, save_dir)
    return fig


def plot_task_cpu_distribution(
    raw_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Runtime-weighted density of per-task CPU core usage per pipeline and machine.

    Each task contributes to the density proportional to its realtime, so the
    curve answers: "across all CPU-time spent, at what core-usage level was the
    pipeline running?" X-axis is cores used (%cpu / 100). Densities are computed
    per replicate via scipy gaussian_kde with realtime weights, then averaged.
    """
    from scipy.stats import gaussian_kde

    machines  = sorted(raw_df["machine"].unique())
    pipelines = [p for p in pipeline_order if p in raw_df["pipeline"].unique()]

    fig, axes = plt.subplots(1, len(machines), figsize=(5.5 * len(machines), 4.5), sharey=False)
    if len(machines) == 1:
        axes = [axes]

    for ax, machine in zip(axes, machines):
        mdf = raw_df[raw_df["machine"] == machine].copy()
        mdf["cores"] = mdf[r"%cpu"] / 100
        x_grid = np.linspace(mdf["cores"].min(), mdf["cores"].max(), 500)

        for pipeline in pipelines:
            pdf = mdf[mdf["pipeline"] == pipeline]
            if pdf.empty:
                continue

            rep_densities = []
            for _, rep in pdf.groupby("replicate"):
                cores   = rep["cores"].values
                weights = rep["realtime"].values.astype(float)
                if len(cores) < 2 or weights.sum() == 0:
                    continue
                try:
                    kde = gaussian_kde(cores, weights=weights)
                    rep_densities.append(kde(x_grid))
                except Exception:
                    continue

            if not rep_densities:
                continue

            mean_density = np.mean(rep_densities, axis=0)
            color = PIPELINE_PALETTE.get(pipeline, "#999999")
            ax.plot(x_grid, mean_density, label=f"nf-core/{pipeline}", color=color, linewidth=1.8)
            if len(rep_densities) > 1:
                ax.fill_between(x_grid,
                                np.min(rep_densities, axis=0),
                                np.max(rep_densities, axis=0),
                                color=color, alpha=0.15)

        ax.set_xlabel("CPU cores used per task")
        ax.set_ylabel("Runtime-weighted density")
        ax.set_title(machine.capitalize())
        ax.legend(title="Pipeline")

    fig.tight_layout()

    if save:
        _save_fig(fig, "task_cpu_distribution", save_dir)
    return fig


# ── Parallel scaling plots ────────────────────────────────────────────────────

def plot_parallel_run_cpu_timeline(
    raw_df: pd.DataFrame,
    machine: str = "ramses",
    pipeline: str = "taxprofiler",
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Three-panel shared-x plot: concurrent CPU cores (top — used vs. allocated,
    solid vs. dashed), concurrent allocated memory [GB] (middle), and
    concurrent peak RSS [GB] (bottom) over normalised time for 1 / 2 / 3
    concurrent instances. Concurrent replicates are grouped by start-time
    proximity and tasks pooled so _concurrent_profile sums across all
    simultaneous instances. Shaded band = min–max across groups.
    """
    df = raw_df[
        (raw_df["machine"] == machine) &
        (raw_df["pipeline"] == pipeline) &
        (raw_df["run"].isin(runs))
    ].copy()
    df["cpu_cores"] = df["%cpu"] / 100
    df["mem_gb"]    = df["memory"] / 1e9
    df["rss_gb"]    = df["peak_rss"] / 1e9

    def _group_concurrent(run_df):
        rep_starts = run_df.groupby("replicate")["start"].min().sort_values()
        groups, cur = [], [rep_starts.index[0]]
        for rep, t in rep_starts.iloc[1:].items():
            if t - rep_starts[cur[-1]] < 5 * 60 * 1000:
                cur.append(rep)
            else:
                groups.append(cur); cur = [rep]
        groups.append(cur)
        return groups

    run_palette = {
        "standard":   _BLUE,
        "parallel-2": _GREEN,
        "parallel-3": _ORANGE,
    }

    fig, (ax_cpu, ax_mem, ax_rss) = plt.subplots(3, 1, figsize=(7, 8), sharex=True)

    for run in runs:
        rdf = df[df["run"] == run]
        if rdf.empty:
            continue
        color = run_palette.get(run, "#999")
        groups = _group_concurrent(rdf)
        n_instances = len(groups[0])
        label = f"{n_instances} instance{'s' if n_instances > 1 else ''}"

        cpu_used_profiles, cpu_alloc_profiles, mem_profiles, rss_profiles = [], [], [], []
        for group in groups:
            tasks = rdf[rdf["replicate"].isin(group)]
            _, cpus_used  = _concurrent_profile(tasks, col="cpu_cores")
            _, cpus_alloc = _concurrent_profile(tasks, col="cpus")
            _, mems = _concurrent_profile(tasks, col="mem_gb")
            _, rsss = _concurrent_profile(tasks, col="rss_gb")
            cpu_used_profiles.append(cpus_used)
            cpu_alloc_profiles.append(cpus_alloc)
            mem_profiles.append(mems)
            rss_profiles.append(rsss)

        norm_t = np.linspace(0, 1, len(cpu_used_profiles[0]))

        ax_cpu.plot(norm_t, np.mean(cpu_used_profiles, axis=0), color=color,
                    linewidth=2, linestyle="-", label=label)
        ax_cpu.fill_between(norm_t, np.min(cpu_used_profiles, axis=0),
                            np.max(cpu_used_profiles, axis=0), color=color, alpha=0.12)
        ax_cpu.plot(norm_t, np.mean(cpu_alloc_profiles, axis=0), color=color,
                    linewidth=1.5, linestyle="--")
        ax_cpu.fill_between(norm_t, np.min(cpu_alloc_profiles, axis=0),
                            np.max(cpu_alloc_profiles, axis=0), color=color, alpha=0.08)

        for ax, profiles in [(ax_mem, mem_profiles), (ax_rss, rss_profiles)]:
            ax.plot(norm_t, np.mean(profiles, axis=0), color=color, linewidth=2, label=label)
            ax.fill_between(norm_t, np.min(profiles, axis=0),
                            np.max(profiles, axis=0), color=color, alpha=0.12)

    ax_cpu.set_ylabel("Concurrent CPUs\n[cores]")
    run_legend = ax_cpu.legend(title="Concurrent runs", loc="upper right")
    ax_cpu.add_artist(run_legend)
    style_handles = [
        Line2D([0], [0], color="0.3", linewidth=2,   linestyle="-",  label="used (%cpu)"),
        Line2D([0], [0], color="0.3", linewidth=1.5, linestyle="--", label="allocated (cpus)"),
    ]
    ax_cpu.legend(handles=style_handles, title="Metric", loc="upper left", fontsize=9)
    ax_mem.set_ylabel("Concurrent allocated\nmemory [GB]")
    ax_rss.set_ylabel("Concurrent peak\nRSS [GB]")
    ax_rss.set_xlabel("Normalised time")
    fig.suptitle(f"nf-core/{pipeline} on {machine.capitalize()} — concurrent resource usage")
    fig.tight_layout()

    if save:
        _save_fig(fig, f"parallel_cpu_timeline_{machine}", save_dir)
    return fig



def plot_parallel_combined(
    energy_df: pd.DataFrame,
    machine: str = "ramses",
    pipeline: str = "taxprofiler",
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    version: str = "4.1",
    idle_scale_col: str = "cpus_concurrent",
    save: bool = False,
    save_dir: str = "out/plots",
    save_name: str = "parallel_combined",
) -> plt.Figure:
    """
    Plugin estimation error vs. concurrent instances, with a bracket on the
    right marking the total swing (max - min of the mean error) for each
    reference series.

    `idle_scale_col` selects which trace column scales RAPL's idle baseline for
    the proportional reference: "cpus_concurrent" (allocated cores, the
    default) or "cpu_usage_concurrent[CPUs]" (measured usage, matching the
    plugin's own convention).
    """
    fig, ax_err = plt.subplots(figsize=(8, 4))
    fig.subplots_adjust(right=0.72)

    df_e = energy_df[energy_df["run"].isin(runs)].copy()
    df_e["RAPL_total[Wh]"]      = df_e["RAPL_workflow[Wh]"]     + df_e["RAPL_baseline[Wh]"]
    df_e["err_cpu_rapl[%]"]     = 100 * (df_e["Plugin_CPU[Wh]"]   - df_e["RAPL_total[Wh]"])      / df_e["RAPL_total[Wh]"]

    # Proportional idle: use the same idle_scale_col as the tables
    # (loaded from summary_execution_trace_runs.tsv, consistent with build_parallel_table)
    total_cores = MACHINE_CORES[machine]
    scale_map = {}
    for run in runs:
        tsv = os.path.join(
            "out", "measurements", machine, version, run,
            "summaries", "summary_execution_trace_runs.tsv",
        )
        if not os.path.exists(tsv):
            continue
        tdf = pd.read_csv(tsv, sep="\t")
        tdf = tdf[tdf["pipeline"] == pipeline]
        if tdf.empty:
            continue
        scale_map[run] = tdf[idle_scale_col].mean() / total_cores

    df_e["idle_scale"] = df_e["run"].map(scale_map)
    df_e["RAPL_proportional[Wh]"] = df_e["RAPL_workflow[Wh]"] + df_e["RAPL_baseline[Wh]"] * df_e["idle_scale"]
    df_e["err_cpu_rapl_prop[%]"]  = 100 * (df_e["Plugin_CPU[Wh]"] - df_e["RAPL_proportional[Wh]"]) / df_e["RAPL_proportional[Wh]"]

    df_e = df_e.sort_values("num_parallel")

    series_e = [
        ("err_cpu_rapl[%]",      "Plugin CPU vs. RAPL-pkg-total", _BLUE, -0.10),
        ("err_cpu_rapl_prop[%]", "Plugin CPU vs. RAPL-pkg-prop",  _PINK,  0.10),
    ]
    x_vals = sorted(df_e["num_parallel"].unique())
    x_map  = {v: i for i, v in enumerate(x_vals)}
    rng = np.random.default_rng(42)

    # Blended transform: x in axes-fraction (for placing brackets right of the
    # plotted data), y in data coords (so brackets line up with each series).
    trans = blended_transform_factory(ax_err.transAxes, ax_err.transData)

    for i, (col, label, color, x_offset) in enumerate(series_e):
        means = []
        for np_val in x_vals:
            sub = df_e[df_e["num_parallel"] == np_val][col].dropna()
            xi  = x_map[np_val]
            ax_err.scatter(xi + rng.uniform(-0.10, 0.10, len(sub)), sub,
                           color=color, edgecolor="white", linewidth=0.4, s=30, alpha=0.7, zorder=3)
            mean, std = sub.mean(), sub.std(ddof=1)
            ax_err.errorbar(xi + x_offset, mean, yerr=std, fmt=".", color=color,
                            capsize=4, capthick=1.5, markersize=9,
                            markeredgecolor="black", markeredgewidth=0.5, zorder=4)
            means.append(mean)
        ax_err.plot([x_map[v] + x_offset for v in x_vals], means,
                    color=color, linewidth=1.5, label=label, zorder=2)

        # Bracket marking the total swing (max - min) of the mean error.
        y0, y1 = min(means), max(means)
        x0, cap = 1.06 + i * 0.16, 0.02
        ax_err.plot([x0, x0 + cap, x0 + cap, x0], [y1, y1, y0, y0],
                    transform=trans, color=color, linewidth=1.2, clip_on=False)
        ax_err.text(x0 + cap + 0.015, (y0 + y1) / 2, f"{y1 - y0:.1f} pp",
                    transform=trans, color=color, fontsize=9, fontweight="bold",
                    va="center", ha="left", clip_on=False)

    ax_err.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax_err.set_xticks(range(len(x_vals)))
    ax_err.set_xticklabels([str(v) for v in x_vals])
    ax_err.set_xlabel(f"Concurrent nf-core/{pipeline} instances")
    ax_err.set_ylabel("Signed error [%]")
    ax_err.legend(loc="lower right")

    if save:
        _save_fig(fig, save_name, save_dir)
    return fig


def plot_parallel_model_comparison(
    series: list[tuple[pd.DataFrame, str, str, str]],
    machine: str = "ramses",
    pipeline: str = "taxprofiler",
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    version: str = "4.1",
    idle_scale_col: str = "cpus_concurrent",
    save: bool = False,
    save_dir: str = "out/plots",
    save_name: str = "parallel_model_comparison",
) -> plt.Figure:
    """
    Plugin CPU estimation error vs. concurrent instances for several CPU
    power models at once, each compared against its own reference. Same
    style as plot_parallel_combined (scatter + errorbar + swing bracket),
    generalized to N series instead of a fixed TDP-vs-total/prop pair.

    `series` is a list of (energy_df, ref, label, color) tuples, where `ref`
    is "prop" (compare Plugin_CPU[Wh] against proportional-idle RAPL) or
    "total" (compare against raw RAPL-pkg-total). Each energy_df needs
    Plugin_CPU[Wh], RAPL_workflow[Wh], RAPL_baseline[Wh], run, and
    num_parallel columns (e.g. par_rapl_df with Plugin_CPU[Wh] swapped for a
    different model's estimate).
    """
    fig, ax_err = plt.subplots(figsize=(8, 4.5))
    fig.subplots_adjust(right=0.72, top=0.8)

    total_cores = MACHINE_CORES[machine]
    scale_map = {}
    for run in runs:
        tsv = os.path.join(
            "out", "measurements", machine, version, run,
            "summaries", "summary_execution_trace_runs.tsv",
        )
        if not os.path.exists(tsv):
            continue
        tdf = pd.read_csv(tsv, sep="\t")
        tdf = tdf[tdf["pipeline"] == pipeline]
        if tdf.empty:
            continue
        scale_map[run] = tdf[idle_scale_col].mean() / total_cores

    x_vals, x_map = None, None
    rng = np.random.default_rng(42)
    trans = blended_transform_factory(ax_err.transAxes, ax_err.transData)
    n = len(series)
    offsets = np.linspace(-0.15, 0.15, n) if n > 1 else [0.0]

    for i, (energy_df, ref, label, color) in enumerate(series):
        df_e = energy_df[energy_df["run"].isin(runs)].copy()
        if ref == "prop":
            df_e["idle_scale"] = df_e["run"].map(scale_map)
            df_e["RAPL_ref[Wh]"] = df_e["RAPL_workflow[Wh]"] + df_e["RAPL_baseline[Wh]"] * df_e["idle_scale"]
        else:
            df_e["RAPL_ref[Wh]"] = df_e["RAPL_workflow[Wh]"] + df_e["RAPL_baseline[Wh]"]
        df_e["err[%]"] = 100 * (df_e["Plugin_CPU[Wh]"] - df_e["RAPL_ref[Wh]"]) / df_e["RAPL_ref[Wh]"]
        df_e = df_e.sort_values("num_parallel")

        if x_vals is None:
            x_vals = sorted(df_e["num_parallel"].unique())
            x_map = {v: j for j, v in enumerate(x_vals)}

        x_offset = offsets[i]
        means = []
        for np_val in x_vals:
            sub = df_e[df_e["num_parallel"] == np_val]["err[%]"].dropna()
            xi = x_map[np_val]
            ax_err.scatter(xi + rng.uniform(-0.08, 0.08, len(sub)), sub,
                           color=color, edgecolor="white", linewidth=0.4, s=30, alpha=0.7, zorder=3)
            mean, std = sub.mean(), sub.std(ddof=1)
            ax_err.errorbar(xi + x_offset, mean, yerr=std, fmt=".", color=color,
                            capsize=4, capthick=1.5, markersize=9,
                            markeredgecolor="black", markeredgewidth=0.5, zorder=4)
            means.append(mean)
        ax_err.plot([x_map[v] + x_offset for v in x_vals], means,
                    color=color, linewidth=1.5, label=label, zorder=2)

        y0, y1 = min(means), max(means)
        x0, cap = 1.06 + i * 0.16, 0.02
        ax_err.plot([x0, x0 + cap, x0 + cap, x0], [y1, y1, y0, y0],
                    transform=trans, color=color, linewidth=1.2, clip_on=False)
        ax_err.text(x0 + cap + 0.015, (y0 + y1) / 2, f"{y1 - y0:.1f} pp",
                    transform=trans, color=color, fontsize=9, fontweight="bold",
                    va="center", ha="left", clip_on=False)

    ax_err.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax_err.set_xticks(range(len(x_vals)))
    ax_err.set_xticklabels([str(v) for v in x_vals])
    ax_err.set_xlabel(f"Concurrent nf-core/{pipeline} instances")
    ax_err.set_ylabel("Signed error [%]")
    ax_err.legend(loc="lower center", bbox_to_anchor=(0.5, 1.02), ncol=n, frameon=False)

    if save:
        _save_fig(fig, save_name, save_dir)
    return fig


def plot_calibration_comparison(
    cpu_data: pd.DataFrame,
    mem_data: pd.DataFrame,
    save: bool = False,
    save_dir: str = "out/plots",
    save_name: str = "calibration_comparison",
) -> plt.Figure:
    """
    Dumbbell plot: default vs. machine-specific calibrated error, one row per
    machine/pipeline, for CPU (TDP vs. linear fit) and memory (default vs.
    machine-specific constant) side by side.

    cpu_data / mem_data: DataFrames with columns "Machine", "Pipeline", and
    exactly two more numeric columns (default error [%], calibrated error
    [%], in that order) -- e.g. from build_calibration_table's numeric
    (unformatted) inputs.
    """
    fig, (ax_cpu, ax_mem) = plt.subplots(
        1, 2, figsize=(10, 0.6 * max(len(cpu_data), len(mem_data)) + 1.5),
        sharex=False,
    )

    def _panel(ax, data, panel_title):
        default_col, calib_col = data.columns[2], data.columns[3]
        rows = data.reset_index(drop=True)
        ys = range(len(rows))
        for y, row in rows.iterrows():
            color = MACHINE_PALETTE.get(row["Machine"].capitalize(), "#999999")
            d, c = row[default_col], row[calib_col]
            ax.plot([d, c], [y, y], color=color, linewidth=1.5, zorder=1)
            ax.scatter([d], [y], facecolors="white", edgecolors=color, linewidths=1.5, s=50, zorder=2)
            ax.scatter([c], [y], facecolors=color, edgecolors=color, linewidths=1.5, s=50, zorder=2)
        ax.axvline(0, color="gray", linestyle="--", linewidth=0.8, zorder=0)
        ax.set_yticks(list(ys))
        ax.set_yticklabels([f"{r['Machine']}/nf-core/{r['Pipeline']}" for _, r in rows.iterrows()])
        ax.invert_yaxis()
        ax.set_xlabel("Signed error vs. proportional-idle reference [%]", fontsize=12)
        ax.set_title(panel_title, fontsize=14)

    _panel(ax_cpu, cpu_data, "CPU: TDP vs. linear fit (calibrated)")
    _panel(ax_mem, mem_data, "Memory: default vs. machine-specific constant")
    _panel_label(ax_cpu, "(a)", dy=1.18)
    _panel_label(ax_mem, "(b)", dy=1.18)

    legend_handles = [
        Line2D([0], [0], marker="o", markerfacecolor="white", markeredgecolor="black",
               linestyle="none", markersize=8, label="Default"),
        Line2D([0], [0], marker="o", markerfacecolor="black", markeredgecolor="black",
               linestyle="none", markersize=8, label="Calibrated"),
    ]
    fig.legend(handles=legend_handles, loc="upper center", bbox_to_anchor=(0.5, 1.02), ncol=2, frameon=False)
    fig.tight_layout()

    if save:
        _save_fig(fig, save_name, save_dir)
    return fig


# ── Percentage-error plots (existing, kept and updated) ──────────────────────

def plot_parallel_cpu_vs_rapl(
    energy_df: pd.DataFrame,
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Signed error (%) of Plugin CPU energy estimate vs. total RAPL package energy,
    for concurrent parallel runs of taxprofiler on Ramses.
    One dot per replicate, mean ± SD line overlaid.
    """
    df = energy_df[energy_df["run"].isin(runs)].copy()
    df["RAPL_total[Wh]"] = df["RAPL_workflow[Wh]"] + df["RAPL_baseline[Wh]"]
    df["error[%]"] = 100 * (df["Plugin_CPU[Wh]"] - df["RAPL_total[Wh]"]) / df["RAPL_total[Wh]"]
    df = df.sort_values("num_parallel")
    df["run"] = pd.Categorical(df["run"], categories=runs, ordered=True)

    color = _BLUE
    fig, ax = plt.subplots(figsize=(5, 4.5))

    for i, run in enumerate(runs):
        sub = df[df["run"] == run]
        if sub.empty:
            continue
        jitter = np.random.default_rng(42).uniform(-0.12, 0.12, len(sub))
        ax.scatter(i + jitter, sub["error[%]"], color=color, edgecolor="white",
                   linewidth=0.4, s=30, alpha=0.7, zorder=3)
        mean = sub["error[%]"].mean()
        std  = sub["error[%]"].std(ddof=1)
        ax.errorbar(i - 0.22, mean, yerr=std, fmt=".", color=color,
                    capsize=4, capthick=1.5, markersize=9,
                    markeredgecolor="black", markeredgewidth=0.5, zorder=4)

    means = [df[df["run"] == r]["error[%]"].mean() for r in runs if not df[df["run"] == r].empty]
    x_means = [i - 0.22 for i, r in enumerate(runs) if not df[df["run"] == r].empty]
    ax.plot(x_means, means, color=color, linewidth=1.2, zorder=2)

    ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax.set_xticks(range(len(runs)))
    ax.set_xticklabels([str(df[df["run"] == r]["num_parallel"].iloc[0]) for r in runs if not df[df["run"] == r].empty])
    ax.set_xlabel("Concurrent taxprofiler instances")
    ax.set_ylabel("Plugin CPU error vs. RAPL-pkg-total [%]")
    if title is not None:
        ax.set_title(title)
    fig.tight_layout()

    if save:
        _save_fig(fig, "parallel_cpu_vs_rapl", save_dir)

    return fig


def plot_parallel_percentage_errors(
    error_df: pd.DataFrame,
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    pipeline_palette: dict[str, str] = PIPELINE_PALETTE,
    pipeline_markers: dict[str, str] = PIPELINE_MARKERS,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Percentage-error dot plot, faceted by estimation method.

    One panel per method; x = run; y = % error.
    Individual trials are coloured by reference (RAPL/Wattmeter) and shaped by pipeline.
    Mean ± SD line per reference overlaid.
    """
    plot_df = error_df[error_df["reference"].isin(["Wattmeter (workflow)", "Wattmeter (total)"])].copy()
    plot_df = plot_df[plot_df["run"].isin(runs)].sort_values("num_parallel", ascending=True)
    plot_df["run"] = pd.Categorical(plot_df["run"], categories=runs)

    methods = plot_df["method"].unique()
    fig, axes = plt.subplots(
        nrows=1, ncols=len(methods),
        figsize=(7 * len(methods), 5),
        sharey=False, squeeze=False,
    )
    axes = axes[0]

    for ax, method in zip(axes, methods):
        data = plot_df[plot_df["method"] == method]

        pipelines_in_data = sorted(data["pipeline"].unique())
        references_in_data = sorted(data["reference"].unique())
        for pipe, reference in product(pipelines_in_data, references_in_data):
            pipe_data = data[(data["pipeline"] == pipe) & (data["reference"] == reference)]
            if pipe_data.empty:
                continue
            x_base = np.array([list(runs).index(r) for r in pipe_data["run"]])
            jitter = np.random.default_rng(42).uniform(-0.18, 0.18, len(pipe_data))
            x_pos = x_base + jitter
            marker = pipeline_markers.get(pipe, "O")
            color = REF_PALETTE.get(reference, "#333333")
            ax.scatter(
                x_pos, pipe_data["signed_error"] * 100,
                color=color, marker=marker, edgecolor="black",
                linewidth=0.3, s=25, alpha=0.55, label=pipe, zorder=3,
            )

        for ref in references_in_data:
            ref_data = data[data["reference"] == ref]
            if ref_data.empty:
                continue
            mapes = []
            x_positions = []
            for run in runs:
                sub = ref_data[ref_data["run"] == run]
                if sub.empty:
                    continue
                mean = sub["signed_error"].mean() * 100
                std = sub["signed_error"].std(ddof=1) * 100
                x_pos = list(runs).index(run) - 0.22
                mapes.append(mean)
                x_positions.append(x_pos)
                ax.errorbar(
                    x_pos, mean, yerr=std, fmt=".",
                    color=REF_PALETTE[ref], capsize=4, capthick=1.5,
                    markersize=8, markeredgecolor="black", markeredgewidth=0.5,
                    zorder=4,
                )
            ax.plot(x_positions, mapes, color=REF_PALETTE[ref])

        ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
        ax.set_xlabel("Number of parallel runs")
        ax.set_ylabel("Percentage error [%]")
        ax.set_xticks(range(len(runs)))
        ax.set_xticklabels([plot_df[plot_df["run"] == run]["num_parallel"].values[0] for run in runs])

        if len(pipelines_in_data) > 1:
            pipe_patches = [
                Line2D([0], [0], color="#ffffff", markerfacecolor="#333333",
                       marker=pipeline_markers.get(pipeline, "O"), label=pipeline)
                for pipeline in pipelines_in_data
            ]
            pipeline_legend = ax.legend(
                handles=pipe_patches, title="Pipeline",
                frameon=True, loc="upper left", bbox_to_anchor=(0.2, 1),
            )
            ax.add_artist(pipeline_legend)

        ref_patches = [Patch(color=REF_PALETTE[r], label=r) for r in references_in_data]
        leg2 = ax.legend(
            handles=ref_patches, title="Reference",
            frameon=True, loc="upper left", bbox_to_anchor=(0, 1),
        )
        ax.add_artist(leg2)

    fig.tight_layout()

    if save:
        _save_fig(fig, "percentage_errors", save_dir)

    return fig
