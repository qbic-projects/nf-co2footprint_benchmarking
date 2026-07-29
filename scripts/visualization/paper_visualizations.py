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

rc_params = {
    "font.size": 14,
    "axes.titlesize": 16,
    "axes.labelsize": 16,
    "axes.titleweight": "normal",
    "xtick.labelsize": 14,
    "ytick.labelsize": 14,
    "legend.fontsize": 12,
    "legend.title_fontsize": 13,
    # Embed fonts as real text (not outlines) in PDF/PS output, per journal
    # figure requirements (e.g. GigaScience) for vector figures.
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
}
sns.set_theme(palette="Set2", color_codes=True, rc=rc_params)

# ── Unified color palette ─────────────────────────────────────────────────────
METHOD_COLOR = {
    "RAPL": "#4C78A8",
    "Wattmeter": "#4C566A",
    "Plugin (post-run TDP)": "#F58518",
    "Plugin session": "#54A24B",
}

CPU_COLOR = "#E45756"
MEM_COLOR = "#72B7B2"
IO_COLOR = "#B07AA1"
PLUGIN_COLOR = METHOD_COLOR["Plugin (post-run TDP)"]
SESSION_COLOR = METHOD_COLOR["Plugin session"]

MODEL_COLOR = {
    "TDP": "#F58518",
    "Linear fit": "#E45756",
    "Linear fit (nf-co2footprint)": "#E45756",
    "Linear fit (realistic K)": "#B07AA1",
    "Ichnos (baseline)": "#9B59B6",
    "Ichnos (min-max)": "#1ABC9C",
    "Ichnos (linear)": "#2980B9",
}
MODEL_ORDER = [
    "TDP",
    "Linear fit",
    "Ichnos (baseline)",
    "Ichnos (min-max)",
    "Ichnos (linear)",
]

# Used in percentage-error plots (reference = what you compare against)
REF_PALETTE = {
    "Wattmeter (workflow)": "#72829A",
    "Wattmeter (total)": METHOD_COLOR["Wattmeter"],
}

PIPELINE_PALETTE = {
    "detaxizer": "#e7298a",
    "taxprofiler": "#7570b3",
    "rnaseq": "#d95f02",
    "demo": "#1b9e77",
}

PIPELINE_MARKERS = {
    "detaxizer": "o",
    "taxprofiler": "D",
    "rnaseq": "X",
    "demo": "*",
}

PIPELINE_ORDER = ["detaxizer", "taxprofiler", "rnaseq"]

MACHINE_PALETTE = {
    "Ramses": METHOD_COLOR["RAPL"],
    "Firefly": METHOD_COLOR["Plugin (post-run TDP)"],
}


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
        label = group["label"]
        color = group["color"]
        segments = group["segments"]

        for j, xval in enumerate(x_vals):
            pdf = df[df[x_col].astype(str) == str(xval)]
            xpos = x[j] + offsets[i]

            running_bottom = 0.0
            total_vals = None
            first = True

            for col, alpha, hatch in segments:
                if col not in pdf.columns or pdf[col].isna().all():
                    continue
                seg_mean = pdf[col].mean()
                ax.bar(
                    xpos,
                    seg_mean,
                    width=bar_w,
                    facecolor=color,
                    alpha=alpha,
                    hatch=hatch,
                    edgecolor="white",
                    linewidth=0.4,
                    bottom=running_bottom,
                    label=label if (j == 0 and first) else "_nolegend_",
                )
                running_bottom += seg_mean
                first = False
                total_vals = (
                    pdf[col].fillna(0)
                    if total_vals is None
                    else total_vals + pdf[col].fillna(0)
                )

            if total_vals is not None:
                ax.scatter(
                    [xpos] * len(total_vals),
                    total_vals,
                    color="0.15",
                    s=20,
                    alpha=0.7,
                    zorder=3,
                    linewidths=0,
                )
    return x


def _energy_legend(fig, has_session):
    """Build grouped legend for energy component plots."""
    _H = lambda lbl: mpatches.Patch(facecolor="none", edgecolor="none", label=lbl)

    def _patch(fc, alpha, lbl, hatch=None):
        return mpatches.Patch(
            facecolor=fc,
            alpha=alpha,
            edgecolor="white",
            linewidth=0.4,
            hatch=hatch,
            label=lbl,
        )

    handles = [
        _H("▶RAPL"),
        _patch(METHOD_COLOR["RAPL"], 1.00, "  workflow"),
        _patch(METHOD_COLOR["RAPL"], 0.30, "  idle baseline"),
        _H("▶Wattmeter"),
        _patch(METHOD_COLOR["Wattmeter"], 1.00, "  workflow"),
        _patch(METHOD_COLOR["Wattmeter"], 0.30, "  idle baseline"),
        _H(""),
        _H("▶Plugin workflow"),
        _patch(PLUGIN_COLOR, 0.85, "  CPU"),
        _patch(PLUGIN_COLOR, 0.85, "  memory", hatch="////"),
    ]
    if has_session:
        handles += [
            _H("▶Plugin session"),
            _patch(SESSION_COLOR, 0.85, "  CPU"),
            _patch(SESSION_COLOR, 0.85, "  memory", hatch="////"),
        ]

    leg = fig.legend(
        handles=handles,
        title="Method / component",
        bbox_to_anchor=(1.01, 0.95),
        loc="upper left",
        handlelength=1.5,
    )
    for text in leg.get_texts():
        if text.get_text().startswith("▶"):
            text.set_fontweight("bold")
            text.set_text(text.get_text()[1:])
    return leg


# ── Energy component plots ────────────────────────────────────────────────────


def plot_energy_components(
    acc: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    separate_pipelines: list[str] = ["rnaseq"],
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Stacked bar chart of RAPL/Wattmeter (workflow + baseline) and Plugin (CPU + memory)
    per pipeline, one panel per machine. Pipelines in `separate_pipelines` get their own
    panel(s) at the right with an independent y-axis; the remaining pipelines share y-axis
    across machines.
    """
    machines = sorted(acc["machine"].unique())

    has_session = (
        "Session_CPU[Wh]" in acc.columns and acc["Session_CPU[Wh]"].notna().any()
    )
    has_rapl_mem = (
        "RAPL_memory_workflow[Wh]" in acc.columns
        and acc["RAPL_memory_workflow[Wh]"].notna().any()
    )

    def _rapl_segments(mdf):
        if (
            has_rapl_mem
            and "RAPL_memory_workflow[Wh]" in mdf.columns
            and mdf["RAPL_memory_workflow[Wh]"].notna().any()
        ):
            return [
                ("RAPL_CPU_workflow[Wh]", 1.00, None),
                ("RAPL_CPU_baseline[Wh]", 0.30, None),
                ("RAPL_memory_workflow[Wh]", 1.00, "////"),
                ("RAPL_memory_baseline[Wh]", 0.30, "////"),
            ]
        return [
            ("RAPL_workflow[Wh]", 1.00, None),
            ("RAPL_baseline[Wh]", 0.30, None),
        ]

    def _bar_groups(mdf):
        groups = [
            {
                "label": "RAPL",
                "color": METHOD_COLOR["RAPL"],
                "segments": _rapl_segments(mdf),
            },
            {
                "label": "Wattmeter",
                "color": METHOD_COLOR["Wattmeter"],
                "segments": [
                    ("Wattmeter_workflow[Wh]", 1.00, None),
                    ("Wattmeter_baseline[Wh]", 0.30, None),
                ],
            },
            {
                "label": "Plugin workflow",
                "color": PLUGIN_COLOR,
                "segments": [
                    ("Plugin_CPU[Wh]", 0.85, None),
                    ("Plugin_memory[Wh]", 0.85, "////"),
                ],
            },
        ]
        if has_session:
            groups.append(
                {
                    "label": "Plugin session",
                    "color": SESSION_COLOR,
                    "segments": [
                        ("Session_CPU[Wh]", 0.85, None),
                        ("Session_memory[Wh]", 0.85, "////"),
                    ],
                }
            )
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
        ax.set_xticklabels(pipes)
        ax.set_ylabel("Energy [Wh]", fontsize=12)
        ax.tick_params(axis="y")
        label = machine.capitalize()
        if any(p in separate_pipelines for p in pipes):
            label += f" ({', '.join(pipes)})"
        ax.set_title(label, fontsize=14)

    # Legend inside the last (rightmost) subplot
    _H = lambda lbl: mpatches.Patch(facecolor="none", edgecolor="none", label=lbl)

    def _patch(fc, alpha, lbl, hatch=None):
        return mpatches.Patch(
            facecolor=fc,
            alpha=alpha,
            edgecolor="white",
            linewidth=0.4,
            hatch=hatch,
            label=lbl,
        )

    handles = [_H("RAPL")]
    if has_rapl_mem:
        handles += [
            _patch(METHOD_COLOR["RAPL"], 1.00, "  pkg"),
            _patch(METHOD_COLOR["RAPL"], 1.00, "  ram", hatch="////"),
            _patch(METHOD_COLOR["RAPL"], 0.30, "  idle (pkg)"),
            _patch(METHOD_COLOR["RAPL"], 0.30, "  idle (ram)", hatch="////"),
        ]
    else:
        handles += [
            _patch(METHOD_COLOR["RAPL"], 1.00, "  workflow"),
            _patch(METHOD_COLOR["RAPL"], 0.30, "  idle baseline"),
        ]
    handles += [
        _H("Wattmeter"),
        _patch(METHOD_COLOR["Wattmeter"], 1.00, "  workflow"),
        _patch(METHOD_COLOR["Wattmeter"], 0.30, "  idle"),
        _H("Plugin workflow"),
        _patch(PLUGIN_COLOR, 0.85, "  CPU"),
        _patch(PLUGIN_COLOR, 0.85, "  memory", hatch="////"),
    ]
    if has_session:
        handles += [
            _H("Plugin session"),
            _patch(SESSION_COLOR, 0.85, "  CPU"),
            _patch(SESSION_COLOR, 0.85, "  memory", hatch="////"),
        ]
    bold_labels = {"RAPL", "Wattmeter", "Plugin workflow", "Plugin session"}
    leg = axes[0].legend(
        handles=handles,
        title="Method / component",
        loc="upper left",
        handlelength=1.5,
        fontsize=10,
    )
    for text in leg.get_texts():
        if text.get_text() in bold_labels:
            text.set_fontweight("bold")

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"energy_components.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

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
    mean(cpu_usage_concurrent) / total_logical_cores and memory idle is scaled
    by mean(memory_concurrent) / total_memory per (machine, pipeline).
    """
    cpu_baseline_cols = [
        "RAPL_baseline[Wh]",
        "RAPL_CPU_baseline[Wh]",
        "Wattmeter_baseline[Wh]",
    ]
    mem_baseline_cols = [
        "RAPL_memory_baseline[Wh]",
    ]

    fracs = (
        trace_df.groupby(["machine", "pipeline"], observed=True)
        .agg(
            cpu_concurrent=("cpu_usage_concurrent[CPUs]", "mean"),
            mem_concurrent=("memory_concurrent[GB]", "mean"),
        )
        .reset_index()
    )
    fracs["cpu_scale"] = fracs["cpu_concurrent"] / fracs["machine"].map(MACHINE_CORES)
    fracs["mem_scale"] = fracs["mem_concurrent"] / fracs["machine"].map(
        MACHINE_MEMORY_GB
    )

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
        save=False,
        save_dir=save_dir,
    )


def plot_linear_ichnos_cpu_comparison(
    model_acc: pd.DataFrame,
    trace_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    One panel per machine (single row), each with its own y-axis scale (Ramses'
    rnaseq otherwise dwarfs every Firefly bar on a shared axis). Both models are
    shown together in each panel against a single combined RAPL-pkg reference bar:
    the idle segment of that bar is itself split into "idle (proportional)" —
    the idle baseline scaled by mean(cpu_usage_concurrent[CPUs]) / total_logical_cores,
    from `trace_df` — and "idle (beyond proportional)", the remainder up to the
    full idle baseline. So the bar's height up to the proportional/beyond-proportional
    boundary is RAPL-pkg-prop (the fair reference for Linear fit, which is fitted
    with proportional idle attribution), and its full height is RAPL-pkg-total
    (the fair reference for Ichnos, which assumes exclusive single-user access
    and applies no idle correction).
    """
    JOIN = ["machine", "pipeline", "replicate"]

    ichnos = model_acc[model_acc["model"].astype(str) == "Ichnos (linear)"][
        JOIN + ["Plugin_CPU[Wh]", "RAPL_workflow[Wh]", "RAPL_baseline[Wh]"]
    ].rename(columns={"Plugin_CPU[Wh]": "Ichnos_CPU[Wh]"})

    linear = model_acc[model_acc["model"].astype(str) == "Linear fit"][
        JOIN + ["Plugin_CPU[Wh]"]
    ].rename(columns={"Plugin_CPU[Wh]": "LinearFit_CPU[Wh]"})

    df = ichnos.merge(linear, on=JOIN, how="inner")

    cpu_scale = (
        trace_df.groupby(["machine", "pipeline"], observed=True)
        .agg(cpu_concurrent=("cpu_usage_concurrent[CPUs]", "mean"))
        .reset_index()
    )
    cpu_scale["cpu_scale"] = cpu_scale["cpu_concurrent"] / cpu_scale["machine"].map(
        MACHINE_CORES
    )
    df = df.merge(
        cpu_scale[["machine", "pipeline", "cpu_scale"]],
        on=["machine", "pipeline"],
        how="left",
    )
    df["RAPL_baseline_prop[Wh]"] = df["RAPL_baseline[Wh]"] * df["cpu_scale"]
    df["RAPL_baseline_excess[Wh]"] = (
        df["RAPL_baseline[Wh]"] - df["RAPL_baseline_prop[Wh]"]
    )

    machines = sorted(df["machine"].unique())

    rapl_segments = [
        ("RAPL_workflow[Wh]", 1.00, None),
        ("RAPL_baseline_prop[Wh]", 0.55, None),
        ("RAPL_baseline_excess[Wh]", 0.20, None),
    ]

    fig, axes = plt.subplots(
        1, len(machines), figsize=(6.5 * len(machines), 5), sharey=False
    )
    if len(machines) == 1:
        axes = [axes]

    _H = lambda lbl: mpatches.Patch(facecolor="none", edgecolor="none", label=lbl)

    def _patch(fc, alpha, lbl, hatch=None):
        return mpatches.Patch(
            facecolor=fc,
            alpha=alpha,
            edgecolor="white",
            linewidth=0.4,
            hatch=hatch,
            label=lbl,
        )

    for ax, machine in zip(axes, machines):
        mdf = df[df["machine"] == machine]
        x_vals = [p for p in pipeline_order if p in mdf["pipeline"].astype(str).values]

        bar_groups = [
            {
                "label": "RAPL-pkg",
                "color": METHOD_COLOR["RAPL"],
                "segments": rapl_segments,
            },
            {
                "label": "Ichnos (linear fit)",
                "color": MODEL_COLOR["Ichnos (linear)"],
                "segments": [("Ichnos_CPU[Wh]", 0.85, None)],
            },
            {
                "label": "nf-co2footprint (linear fit)",
                "color": MODEL_COLOR["Linear fit"],
                "segments": [("LinearFit_CPU[Wh]", 0.85, None)],
            },
        ]
        x = _draw_stacked_bars(ax, mdf, "pipeline", x_vals, bar_groups)
        ax.set_xticks(x)
        ax.set_xticklabels(x_vals)
        ax.set_ylabel("CPU energy [Wh]", fontsize=12)
        ax.set_title(machine.capitalize(), fontsize=14)

        handles = [
            _H("RAPL-pkg"),
            _patch(METHOD_COLOR["RAPL"], 1.00, "  workflow"),
            _patch(METHOD_COLOR["RAPL"], 0.55, "  idle (proportional)"),
            _patch(METHOD_COLOR["RAPL"], 0.20, "  idle (beyond proportional)"),
            _H("Ichnos (linear fit)"),
            _patch(MODEL_COLOR["Ichnos (linear)"], 0.85, "  CPU"),
            _H("nf-co2footprint (linear fit)"),
            _patch(MODEL_COLOR["Linear fit"], 0.85, "  CPU"),
        ]
        bold_labels = {
            "RAPL-pkg",
            "Ichnos (linear fit)",
            "nf-co2footprint (linear fit)",
        }
        leg = ax.legend(
            handles=handles,
            title="Reference / model",
            loc="upper left",
            handlelength=1.5,
            fontsize=10,
        )
        for text in leg.get_texts():
            if text.get_text() in bold_labels:
                text.set_fontweight("bold")

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, "linear_ichnos_cpu_comparison.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

    return fig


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
    One row per machine, one column per pipeline. Each panel compares, for three
    model/idle-attribution combinations, a paired "Est." (model) vs. "RAPL"
    (true) stacked bar: dynamic/workflow energy at the bottom, idle on top.

    `fit_method` selects which Ichnos calibration fit supplies the shared
    slope/intercept for the first two groups: "linear" (unconstrained
    regression through all calibration points) or "minmax" (straight line
    through just the idle and full-load calibration points).

    - Ichnos (full active-time): Ichnos's own raw (non-idle-adjusted) fit
      for the dynamic term; idle = intercept x full wall-clock run
      duration, matching Ichnos's exclusive-machine-ownership convention.
    - nf-co2footprint (allocated cores): the same Ichnos fit for the
      dynamic term, but idle = intercept x mean *allocated* concurrent cores
      / machine cores.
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
    ichnos_model_name = {"linear": "Ichnos (linear)", "minmax": "Ichnos (min-max)"}[
        fit_method
    ]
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
            max_watts = (
                float(ys[xs == threads][0]) if threads in xs else float(ys.max())
            )
            a_per_core, b_raw = (max_watts - min_watts) / threads, min_watts
        else:
            a_raw, b_raw = np.polyfit(xs / threads, ys, 1)
            a_per_core = a_raw / threads

        trace_frames, rapl_frames = [], []
        for run_name in runs[machine]:
            pt = (
                base_dir
                / machine
                / version[machine]
                / run_name
                / "summaries"
                / "summary_execution_trace_runs.tsv"
            )
            pr = (
                base_dir
                / machine
                / version[machine]
                / run_name
                / "summaries"
                / "summary_rapl_runs.tsv"
            )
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
    fig, axes = plt.subplots(
        len(machines),
        n_cols,
        figsize=(5.2 * n_cols, 5.5 * len(machines)),
        squeeze=False,
    )

    DYNAMIC_COLOR = "#4C78A8"
    WORKFLOW_COLOR = "#54A24B"
    IDLE_COLORS = {"ichnos": "#E45756", "alloc": "#F58518", "usage": "#B07AA1"}
    groups = [
        (
            f"Ichnos ({fit_label})\n(full active-time)",
            "dynamic_Wh",
            "idle_full_ichnos",
            "rapl_idle_full",
            "ichnos",
        ),
        (
            f"nf-co2footprint ({fit_label})\n(allocated cores)",
            "dynamic_Wh",
            "idle_alloc",
            "rapl_idle_alloc",
            "alloc",
        ),
        (
            "nf-co2footprint (TDP)\n(measured usage)",
            "tdp_dynamic_Wh",
            None,
            "rapl_idle_usage",
            "usage",
        ),
    ]
    bar_w = 0.35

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
            for gi, (label, dynamic_col, idle_col, rapl_idle_col, key) in enumerate(
                groups
            ):
                color = IDLE_COLORS[key]
                base = gi * 2.2
                x_est, x_rapl = base, base + bar_w * 1.3

                dyn = row[dynamic_col]
                idle = row[idle_col] if idle_col is not None else 0.0
                # TDP has no fitted intercept, so any idle actually present in the
                # measured power is folded into this single estimate and cannot be
                # separated out — same blue as the dynamic segment, hatched to flag
                # that it is not a clean dynamic-only value (avoids reusing the gray
                # used for "+ Idle (model)", which would be misleading here).
                dyn_hatch = "xx" if idle_col is None else None
                ax.bar(
                    x_est,
                    dyn,
                    color=DYNAMIC_COLOR,
                    width=bar_w,
                    hatch=dyn_hatch,
                    label="Dynamic (model)"
                    if (mi == 0 and ci == 0 and gi == 0)
                    else "_nolegend_",
                )
                if idle_col is not None:
                    ax.bar(
                        x_est, idle, bottom=dyn, color=color, width=bar_w, alpha=0.85
                    )
                ax.annotate(
                    f"{dyn + idle:.0f}",
                    xy=(x_est, dyn + idle),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="center",
                    fontsize=8.5,
                    fontweight="bold",
                )

                rwf = row["rapl_workflow"]
                ridle = row[rapl_idle_col]
                ax.bar(
                    x_rapl,
                    rwf,
                    color=WORKFLOW_COLOR,
                    width=bar_w,
                    alpha=0.5,
                    label="RAPL workflow (true)"
                    if (mi == 0 and ci == 0 and gi == 0)
                    else "_nolegend_",
                )
                ax.bar(
                    x_rapl,
                    ridle,
                    bottom=rwf,
                    color=color,
                    width=bar_w,
                    alpha=0.35,
                    hatch="//",
                    label="RAPL idle, scaled (true)"
                    if (mi == 0 and ci == 0 and gi == 0)
                    else "_nolegend_",
                )
                ax.annotate(
                    f"{rwf + ridle:.0f}",
                    xy=(x_rapl, rwf + ridle),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="center",
                    fontsize=8.5,
                    fontweight="bold",
                )

                # Error of the model estimate relative to its own true RAPL reference.
                err_pct = 100 * ((dyn + idle) - (rwf + ridle)) / (rwf + ridle)
                top = max(dyn + idle, rwf + ridle)
                ax.annotate(
                    f"{err_pct:+.0f}%",
                    xy=((x_est + x_rapl) / 2, top),
                    xytext=(0, 16),
                    textcoords="offset points",
                    ha="center",
                    fontsize=9,
                    fontweight="bold",
                    color=color,
                    bbox=dict(
                        boxstyle="round,pad=0.15",
                        facecolor="white",
                        edgecolor=color,
                        linewidth=0.8,
                    ),
                )

                xticks += [x_est, x_rapl]
                xlabels += ["Est.", "RAPL"]
                ax.annotate(
                    label,
                    xy=((x_est + x_rapl) / 2, 0),
                    xytext=(0, -46),
                    textcoords="offset points",
                    ha="center",
                    fontsize=8.5,
                )

            ax.set_xticks(xticks)
            ax.set_xticklabels(xlabels, fontsize=8)
            ax.tick_params(axis="x", pad=12)
            ax.set_title(f"{machine.capitalize()} {pipeline}", fontsize=12)
            if ci == 0:
                ax.set_ylabel("CPU energy [Wh]")
            ax.set_ylim(top=ax.get_ylim()[1] * 1.22)
            ax.margins(x=0.08)

    # Column-major legend fill: ordering here as [col0 top-to-bottom, col1 top-to-bottom]
    # puts each "+ Idle" swatch directly beside the base color it stacks onto.
    handles = [
        mpatches.Patch(
            color=DYNAMIC_COLOR,
            label="Dynamic energy (model estimate from fitted power curve)",
        ),
        mpatches.Patch(
            color=WORKFLOW_COLOR,
            alpha=0.5,
            label="RAPL workflow energy (measured, non-idle)",
        ),
        mpatches.Patch(
            facecolor="white",
            edgecolor="0.3",
            label="Δ% = error of Est. total relative to its own RAPL total",
        ),
        mpatches.Patch(
            color="0.4",
            alpha=0.85,
            label="+ Idle energy (model estimate, added on top)",
        ),
        mpatches.Patch(
            color="0.4",
            alpha=0.35,
            hatch="//",
            label="+ Idle energy (RAPL-measured, scaled to comparison)",
        ),
    ]
    fig.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.05),
        ncol=2,
        fontsize=9,
    )
    fig.suptitle("Model estimate vs. RAPL-measured breakdown", y=1.14, fontsize=13)
    fig.text(
        0.5,
        -0.02,
        "TDP has no fitted intercept, so its bar is a single dynamic+idle estimate that cannot be split into segments.",
        ha="center",
        fontsize=8,
        style="italic",
    )
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        suffix = "" if fit_method == "linear" else f"_{fit_method}"
        fig.savefig(
            os.path.join(save_dir, f"idle_attribution_explainer{suffix}.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

    return fig


def plot_dynamic_only_comparison(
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
    One row per machine, one column per pipeline. For Ichnos and the
    nf-co2footprint hybrid (Ichnos slope/intercept + allocated-core idle),
    strips the true turbostat-measured idle power (not the fitted intercept)
    out of each tool's own total estimate — full active-time for Ichnos,
    allocated core-hours for the hybrid — leaving just the "actual dynamic"
    energy implied by that estimate. RAPL is shown as its plain workflow
    (non-idle) energy on both sides, so both bars in a pair are dynamic-only
    quantities with no idle in either of them.

    "Full active-time" here is computed exactly as Ichnos's own
    compute_active_time_per_host does: task start/complete intervals are
    merged (deduplicating concurrent overlap) into the true union of time
    during which any task was running — not RAPL's measured session runtime,
    which also counts brief gaps between tasks.
    """
    from scripts.evaluation.accuracy_stats import load_raw_execution_traces

    def _merged_active_hours(task_df: pd.DataFrame) -> float:
        ivs = sorted(zip(task_df["start"], task_df["complete"]))
        if not ivs:
            return 0.0
        merged = [list(ivs[0])]
        for s, e in ivs[1:]:
            if s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        return sum(e - s for s, e in merged) / 1000 / 3600

    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"
    if fit_method not in ("linear", "minmax"):
        raise ValueError(f"fit_method must be 'linear' or 'minmax', got {fit_method!r}")
    ichnos_model_name = {"linear": "Ichnos (linear)", "minmax": "Ichnos (min-max)"}[
        fit_method
    ]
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
        min_watts = float(ys[xs == 0][0]) if 0 in xs else float(ys.min())
        if fit_method == "minmax":
            max_watts = (
                float(ys[xs == threads][0]) if threads in xs else float(ys.max())
            )
            a_per_core, b_raw = (max_watts - min_watts) / threads, min_watts
        else:
            a_raw, b_raw = np.polyfit(xs / threads, ys, 1)
            a_per_core = a_raw / threads

        trace_frames, rapl_frames = [], []
        for run_name in runs[machine]:
            pt = (
                base_dir
                / machine
                / version[machine]
                / run_name
                / "summaries"
                / "summary_execution_trace_runs.tsv"
            )
            pr = (
                base_dir
                / machine
                / version[machine]
                / run_name
                / "summaries"
                / "summary_rapl_runs.tsv"
            )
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
        )
        rapl_g = rapl.groupby("pipeline", observed=True).agg(
            rapl_workflow=("energy_consumption[Wh]", "mean"),
        )

        raw = load_raw_execution_traces(
            version=version[machine],
            machines=[machine],
            runs=runs[machine],
            exclude_pipelines=["demo"],
        )
        active_h = (
            raw.groupby(["pipeline", "replicate"])
            .apply(_merged_active_hours, include_groups=False)
            .groupby("pipeline")
            .mean()
        )

        pipes = [p for p in pipeline_order if p in trace_g.index]
        pipelines_by_machine[machine] = pipes

        for pipeline in pipes:
            dynamic_Wh = a_per_core * trace_g.loc[pipeline, "cpu_usage_time"]
            idle_alloc_Wh = (b_raw / threads) * trace_g.loc[pipeline, "cpu_time"]

            ichnos_actual = model_acc[
                (model_acc["model"] == ichnos_model_name)
                & (model_acc["pipeline"] == pipeline)
                & (model_acc["machine"] == machine)
            ]["Plugin_CPU[Wh]"].mean()

            idle_true_full = min_watts * active_h.loc[pipeline]
            idle_true_alloc = (min_watts / threads) * trace_g.loc[pipeline, "cpu_time"]
            # Hypothetical: what if the plugin added idle the same way Ichnos does
            # (intercept x full active-time) instead of its own allocated-core
            # convention? Isolates whether the two tools' dynamic term really agrees
            # once the idle-attribution convention itself is held constant.
            idle_full_Wh = b_raw * active_h.loc[pipeline]

            rows_data[(machine, pipeline)] = dict(
                ichnos_dynamic_only=ichnos_actual - idle_true_full,
                plugin_dynamic_only=(dynamic_Wh + idle_alloc_Wh) - idle_true_alloc,
                plugin_dynamic_only_fullruntime=(dynamic_Wh + idle_full_Wh)
                - idle_true_full,
                rapl_workflow=rapl_g.loc[pipeline, "rapl_workflow"],
            )

    n_cols = max(len(p) for p in pipelines_by_machine.values())
    fig, axes = plt.subplots(
        len(machines),
        n_cols,
        figsize=(5.8 * n_cols, 5.5 * len(machines)),
        squeeze=False,
    )

    WORKFLOW_COLOR = "#54A24B"
    GROUP_COLORS = {"ichnos": "#E45756", "alloc": "#F58518"}
    groups = [
        (
            f"Ichnos ({fit_label})\n(full active-time)",
            "ichnos_dynamic_only",
            "ichnos",
            None,
        ),
        (
            f"nf-co2footprint ({fit_label})\n(allocated cores)",
            "plugin_dynamic_only",
            "alloc",
            None,
        ),
        (
            f"nf-co2footprint ({fit_label})\n(full active-time, hypothetical)",
            "plugin_dynamic_only_fullruntime",
            "alloc",
            "//",
        ),
    ]
    bar_w = 0.35

    for mi, machine in enumerate(machines):
        pipes = pipelines_by_machine[machine]
        for ci in range(n_cols):
            ax = axes[mi][ci]
            if ci >= len(pipes):
                ax.axis("off")
                continue
            pipeline = pipes[ci]
            row = rows_data[(machine, pipeline)]
            rwf = row["rapl_workflow"]

            xticks, xlabels = [], []
            for gi, (label, est_col, key, hatch) in enumerate(groups):
                color = GROUP_COLORS[key]
                base = gi * 2.2
                x_est, x_rapl = base, base + bar_w * 1.3

                est = row[est_col]
                ax.bar(
                    x_est,
                    est,
                    color=color,
                    width=bar_w,
                    hatch=hatch,
                    label="Dynamic-only estimate"
                    if (mi == 0 and ci == 0 and gi == 0)
                    else "_nolegend_",
                )
                ax.bar(
                    x_rapl,
                    rwf,
                    color=WORKFLOW_COLOR,
                    width=bar_w,
                    alpha=0.5,
                    label="RAPL workflow (true)"
                    if (mi == 0 and ci == 0 and gi == 0)
                    else "_nolegend_",
                )

                for x, v in [(x_est, est), (x_rapl, rwf)]:
                    va, dy = ("bottom", 3) if v >= 0 else ("top", -3)
                    ax.annotate(
                        f"{v:.0f}",
                        xy=(x, v),
                        xytext=(0, dy),
                        textcoords="offset points",
                        ha="center",
                        va=va,
                        fontsize=8.5,
                        fontweight="bold",
                    )

                err_pct = 100 * (est - rwf) / rwf
                top = max(est, rwf, 0)
                ax.annotate(
                    f"{err_pct:+.0f}%",
                    xy=((x_est + x_rapl) / 2, top),
                    xytext=(0, 16),
                    textcoords="offset points",
                    ha="center",
                    fontsize=9,
                    fontweight="bold",
                    color=color,
                    bbox=dict(
                        boxstyle="round,pad=0.15",
                        facecolor="white",
                        edgecolor=color,
                        linewidth=0.8,
                    ),
                )

                xticks += [x_est, x_rapl]
                xlabels += ["Est.", "RAPL"]
                ax.annotate(
                    label,
                    xy=((x_est + x_rapl) / 2, 0),
                    xytext=(0, -46),
                    textcoords="offset points",
                    ha="center",
                    fontsize=8.5,
                )

            ax.axhline(0, color="0.5", linewidth=0.8)
            ax.set_xticks(xticks)
            ax.set_xticklabels(xlabels, fontsize=8)
            ax.tick_params(axis="x", pad=12)
            ax.set_title(f"{machine.capitalize()} {pipeline}", fontsize=12)
            if ci == 0:
                ax.set_ylabel("CPU energy [Wh]")
            ylim = ax.get_ylim()
            ax.set_ylim(
                top=ylim[1] * 1.22, bottom=ylim[0] * 1.1 if ylim[0] < 0 else ylim[0]
            )
            ax.margins(x=0.08)

    handles = [
        mpatches.Patch(
            color=GROUP_COLORS["ichnos"], label="Ichnos dynamic-only estimate"
        ),
        mpatches.Patch(
            color=GROUP_COLORS["alloc"], label="nf-co2footprint (allocated-core idle)"
        ),
        mpatches.Patch(
            color=GROUP_COLORS["alloc"],
            hatch="//",
            label="nf-co2footprint (full-runtime idle, hypothetical)",
        ),
        mpatches.Patch(
            color=WORKFLOW_COLOR,
            alpha=0.5,
            label="RAPL workflow energy (measured, non-idle)",
        ),
        mpatches.Patch(
            facecolor="white",
            edgecolor="0.3",
            label="Δ% = error of Est. relative to RAPL workflow",
        ),
    ]
    fig.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.07),
        ncol=2,
        fontsize=9,
    )
    fig.suptitle("Dynamic-only estimate vs. RAPL workflow energy", y=1.18, fontsize=13)
    fig.text(
        0.5,
        -0.02,
        'Idle removed using turbostat\'s measured minimum power (not the fitted intercept). "Full active-time" '
        "is the merged union of task-running intervals, exactly as Ichnos computes it. The hatched nf-co2footprint "
        "bar recomputes its idle the same way (intercept x full active-time, not allocated core-hours), to "
        "isolate whether the dynamic term alone agrees between the two tools.",
        ha="center",
        fontsize=8,
        style="italic",
    )
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        suffix = "" if fit_method == "linear" else f"_{fit_method}"
        fig.savefig(
            os.path.join(save_dir, f"dynamic_only_comparison{suffix}.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

    return fig


def plot_parallel_energy(
    par_acc: pd.DataFrame,
    machine: str = "ramses",
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Stacked bar chart of energy vs. number of parallel instances (taxprofiler on one machine).
    """
    has_session = (
        "Session_CPU[Wh]" in par_acc.columns
        and par_acc["Session_CPU[Wh]"].notna().any()
    )

    bar_groups = [
        {
            "label": "RAPL",
            "color": METHOD_COLOR["RAPL"],
            "segments": [
                ("RAPL_workflow[Wh]", 1.00, None),
                ("RAPL_baseline[Wh]", 0.30, None),
            ],
        },
        {
            "label": "Wattmeter",
            "color": METHOD_COLOR["Wattmeter"],
            "segments": [
                ("Wattmeter_workflow[Wh]", 1.00, None),
                ("Wattmeter_baseline[Wh]", 0.30, None),
            ],
        },
        {
            "label": "Plugin workflow",
            "color": PLUGIN_COLOR,
            "segments": [
                ("Plugin_CPU[Wh]", 0.85, None),
                ("Plugin_memory[Wh]", 0.85, "////"),
            ],
        },
    ]
    if has_session:
        bar_groups.append(
            {
                "label": "Plugin session",
                "color": SESSION_COLOR,
                "segments": [
                    ("Session_CPU[Wh]", 0.85, None),
                    ("Session_memory[Wh]", 0.85, "////"),
                ],
            }
        )

    x_vals = sorted(par_acc["num_parallel"].unique())
    fig, ax = plt.subplots(figsize=(7, 4.5))
    x = _draw_stacked_bars(ax, par_acc, "num_parallel", x_vals, bar_groups)
    ax.set_xticks(x)
    ax.set_xticklabels([str(n) for n in x_vals])
    ax.set_xlabel("# concurrent taxprofiler instances")
    ax.set_ylabel("Energy [Wh]")
    ax.set_title(f"Taxprofiler energy vs. parallelism — {machine.capitalize()}")

    _energy_legend(fig, has_session)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"parallel_energy_{machine}.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

    return fig


# ── Model comparison plots ────────────────────────────────────────────────────


def plot_model_comparison(
    model_acc: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    2-row × n_machines grid. Top row: plugin total error vs. RAPL (pkg + memory) total;
    bottom row: plugin total error vs. Wattmeter total. Each cell shows boxes + dots.
    """
    machines = sorted(model_acc["machine"].unique())
    present_models = [
        m for m in MODEL_ORDER if m in model_acc["model"].astype(str).values
    ]
    n_pipes = max(
        len(
            [
                p
                for p in pipeline_order
                if p
                in model_acc[model_acc["machine"] == m]["pipeline"].astype(str).values
            ]
        )
        for m in machines
    )
    row_h = max(3.5, n_pipes * len(present_models) * 0.38 + 1.2)

    rapl_col = (
        "error_vs_rapl_combined[%]"
        if "error_vs_rapl_combined[%]" in model_acc.columns
        and model_acc["error_vs_rapl_combined[%]"].notna().any()
        else "error_vs_rapl[%]"
    )
    references = [
        (rapl_col, "Total vs. RAPL (pkg + memory)"),
        ("error_vs_wm_total[%]", "Total vs. Wattmeter (total)"),
    ]

    fig, axes = plt.subplots(
        2,
        len(machines),
        figsize=(9 * len(machines), row_h * 2),
        sharey=False,
        sharex="col",
        squeeze=False,
    )

    for row, (err_col, row_label) in enumerate(references):
        for col, machine in enumerate(machines):
            ax = axes[row][col]
            mdf = model_acc[model_acc["machine"] == machine].copy()
            pipelines = [
                p for p in pipeline_order if p in mdf["pipeline"].astype(str).values
            ]
            mdf["pipeline"] = pd.Categorical(
                mdf["pipeline"].astype(str), categories=pipelines, ordered=True
            )
            mdf["model"] = pd.Categorical(
                mdf["model"].astype(str), categories=present_models, ordered=True
            )

            plot_df = mdf.dropna(subset=[err_col])
            sns.boxplot(
                data=plot_df,
                x=err_col,
                y="pipeline",
                hue="model",
                palette=MODEL_COLOR,
                hue_order=present_models,
                orient="h",
                dodge=True,
                width=0.6,
                fliersize=0,
                linewidth=1,
                legend=False,
                ax=ax,
            )
            sns.stripplot(
                data=plot_df,
                x=err_col,
                y="pipeline",
                hue="model",
                palette=MODEL_COLOR,
                hue_order=present_models,
                orient="h",
                dodge=True,
                jitter=0.12,
                size=5,
                alpha=0.7,
                marker="o",
                linewidth=0.3,
                edgecolor="white",
                legend=False,
                ax=ax,
            )

            ax.axvline(0, color="0.3", linewidth=1, linestyle="--")
            ax.set_xlabel("Signed error [%]")
            ax.set_ylabel("Pipeline" if col == 0 else "")
            ax.set_title(machine.capitalize() if row == 0 else "")
            if col == len(machines) - 1:
                ax.yaxis.set_label_position("right")
                ax.set_ylabel(row_label, rotation=270, labelpad=14)

    model_handles = [
        mpatches.Patch(color=MODEL_COLOR[m], label=m) for m in present_models
    ]
    fig.legend(
        handles=model_handles,
        title="Model",
        bbox_to_anchor=(1.01, 0.95),
        loc="upper left",
    )
    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"model_comparison.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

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
    avg = (
        all_runs.groupby("load")
        .agg(
            n_cores=("n_cores", "first"),
            total_power_mean=("total_power", "mean"),
        )
        .reset_index()
    )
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
    ax.errorbar(
        avg["load"],
        avg["mean"],
        yerr=avg["std"],
        marker="o",
        capsize=3,
        color="#4C78A8",
    )
    ax.set_xlabel("CPU load [%]")
    ax.set_ylabel("DRAM power [W]")
    ax.set_ylim(bottom=0)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"{machine}_dram_power_curve.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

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
    Line plots of CPU power model curves overlaid on turbostress measurements,
    one panel per machine. Includes a proportional-idle-adjusted turbostress spline.
    """
    from scipy.interpolate import CubicSpline

    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    machine_configs = {
        m: base_dir / m / "machine_config.json" for m in ["firefly", "ramses"]
    }
    machines = [m for m, p in machine_configs.items() if p.exists()]

    ichnos_nodes_path = Path("assets") / "node_config_ichnos.json"
    ichnos_nodes = (
        json.loads(ichnos_nodes_path.read_text()) if ichnos_nodes_path.exists() else {}
    )

    _ICHNOS_COLOR = {
        "Ichnos (baseline)": "#9B59B6",
        "Ichnos (min-max)": "#1ABC9C",
        "Ichnos (linear)": "#2980B9",
    }

    fig, axes = plt.subplots(
        1, len(machines), figsize=(7 * len(machines), 4.5), sharey=False
    )
    if len(machines) == 1:
        axes = [axes]

    for ax, machine in zip(axes, machines):
        cfg = json.loads(machine_configs[machine].read_text())
        tdp = cfg["tdp_per_core"]
        threads = cfg["logical_cores"]
        n_cores = np.linspace(0, threads, 300)
        core_frac = n_cores / threads

        # TDP: model(1.0) x N_active (TDP has no intercept, so this is exact).
        # Linear fit: evaluate the fitted function itself across the full core-fraction
        # range and scale by total threads, so the intercept (fixed baseline across all
        # threads) and slope (marginal cost of active cores) both show up in the curve.
        linear_model_fn = _parse_model(cfg["cpu_power_model_linear"])
        models = {
            "TDP": lambda x, t=tdp, th=threads: t * x * th,
            "Linear fit (nf-co2footprint)": lambda x, fn=linear_model_fn, th=threads: (
                fn(x) * th
            ),
        }
        # Optional: fit calibrated against the active-core-count sweep (weighted toward
        # the K values real tasks actually use), rather than all-64-cores-co-loaded duty cycle.
        if "cpu_power_model_linear_realistic" in cfg:
            realistic_fn = _parse_model(cfg["cpu_power_model_linear_realistic"])
            models["Linear fit (realistic K)"] = lambda x, fn=realistic_fn, th=threads: (
                fn(x) * th
            )

        load_pct = core_frac * 100

        ts_runs, ts_avg = _load_ts_points(machine, threads, ts_dir)
        if not ts_runs.empty:
            ax.scatter(
                ts_runs["load"],
                ts_runs["total_power"],
                color="0.5",
                s=20,
                alpha=0.4,
                zorder=2,
                label="_nolegend_",
            )
            ax.plot(
                ts_avg["load"],
                ts_avg["total_power_mean"],
                color="0.2",
                linewidth=1.5,
                linestyle=":",
                marker="o",
                markersize=5,
                zorder=3,
                label="Turbostress (avg)",
            )

            xs = ts_avg["n_cores"].values.astype(float)
            ys = ts_avg["total_power_mean"].values.astype(float)
            idle_W = float(ys[xs == 0][0]) if 0 in xs else float(ys.min())
            ys_prop = ys - idle_W + idle_W * (xs / threads)
            spline_prop = CubicSpline(xs, ys_prop, extrapolate=True)
            ax.plot(
                load_pct,
                np.clip(spline_prop(n_cores), 0, None),
                color="#54A24B",
                linewidth=2,
                label="Turbostress spline (prop. idle)",
            )

        for model_name, fn in models.items():
            ax.plot(
                load_pct,
                fn(core_frac),
                label=model_name,
                color=MODEL_COLOR[model_name],
                linewidth=2,
            )

        if machine in ichnos_nodes:
            nc = ichnos_nodes[machine]
            gov = nc["default"]
            coeff, inter = gov["linear"]
            ax.plot(
                load_pct,
                coeff * load_pct + inter,
                label="Linear fit (Ichnos)",
                color=_ICHNOS_COLOR["Ichnos (linear)"],
                linewidth=2,
            )

        ax.set_xlabel("Machine utilization [%]")
        ax.set_ylabel("CPU power [W]")
        ax.set_title(machine.capitalize())
        ax.set_xlim(0, 100)
        if ax == axes[0]:
            ax.legend(title="Model / data")

        if parallel_cpus and machine in parallel_cpus:
            for n_inst, mean_cpus in parallel_cpus[machine].items():
                mean_pct = mean_cpus / threads * 100
                ax.axvline(
                    mean_pct, color="gray", linestyle="--", linewidth=0.8, alpha=0.6
                )
                ax.annotate(
                    f"{n_inst}×",
                    xy=(mean_pct, ax.get_ylim()[1] * 0.95),
                    fontsize=10,
                    fontweight="bold",
                    ha="center",
                    color="0.3",
                )

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"cpu_power_model_curves.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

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
    machine_colors = {
        m: MACHINE_PALETTE.get(m.capitalize(), "#999999") for m in machines
    }
    pipelines = [p for p in pipeline_order if p in trace_df["pipeline"].unique()]

    df = trace_df[trace_df["pipeline"].isin(pipelines)].copy()
    df["io[GB]"] = df["read[GB]"] + df["write[GB]"]

    # Palette: full color = allocated, lighter = used
    paired_palette = {}
    for m, c in machine_colors.items():
        paired_palette[f"{m} allocated"] = c
        paired_palette[f"{m} used"] = _lighten(c)
    hue_order_paired = [
        f"{m} {v}" for m in sorted(machines) for v in ["allocated", "used"]
    ]

    panels = [
        ("cpu_time[CPUh]", "cpu_usage_time[CPUh]", "CPU-time [CPU·h]", False),
        ("mem_time[GBh]", "peak_rss_time[GBh]", "Memory-time [GB·h]", False),
        (None, "io[GB]", "Total I/O [GB]", True),
    ]

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.5))

    for ax, (alloc_col, used_col, ylabel, log_scale) in zip(axes, panels):
        if alloc_col is not None:
            long = pd.concat(
                [
                    df[["pipeline", "machine", alloc_col]]
                    .rename(columns={alloc_col: "value"})
                    .assign(variant="allocated"),
                    df[["pipeline", "machine", used_col]]
                    .rename(columns={used_col: "value"})
                    .assign(variant="used"),
                ]
            )
            long["hue_key"] = long["machine"] + " " + long["variant"]
            sns.barplot(
                data=long,
                x="pipeline",
                y="value",
                hue="hue_key",
                palette=paired_palette,
                hue_order=hue_order_paired,
                order=pipelines,
                ax=ax,
                dodge=True,
                errorbar=None,
                alpha=0.85,
            )
            sns.stripplot(
                data=long,
                x="pipeline",
                y="value",
                hue="hue_key",
                palette=paired_palette,
                hue_order=hue_order_paired,
                order=pipelines,
                ax=ax,
                dodge=True,
                size=4,
                alpha=0.85,
                legend=False,
                edgecolor="white",
                linewidth=0.3,
            )
        else:
            sns.barplot(
                data=df,
                x="pipeline",
                y=used_col,
                hue="machine",
                palette=machine_colors,
                order=pipelines,
                ax=ax,
                dodge=True,
                errorbar=None,
                alpha=0.85,
            )
            sns.stripplot(
                data=df,
                x="pipeline",
                y=used_col,
                hue="machine",
                palette=machine_colors,
                order=pipelines,
                ax=ax,
                dodge=True,
                size=5,
                alpha=0.85,
                legend=False,
                edgecolor="white",
                linewidth=0.3,
            )

        ax.set_xlabel("")
        ax.set_ylabel(ylabel)
        ax.set_xticks(range(len(pipelines)))
        ax.set_xticklabels(pipelines, rotation=0, ha="center")
        if log_scale:
            ax.set_yscale("log")
        if ax is not axes[0]:
            ax.get_legend().remove()
        else:
            ax.legend(
                title="Machine · type",
            )

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"resource_requirements.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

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
    machines = sorted(trace_df["machine"].unique())

    df = trace_df[trace_df["pipeline"].isin(pipelines)].copy()
    df["io[GB]"] = df["read[GB]"] + df["write[GB]"]

    metrics = [
        ("cpu_time[CPUh]", "CPU-time\n[CPU·h]"),
        ("cpu_usage_time[CPUh]", "CPU usage-\ntime [CPU·h]"),
        ("mem_time[GBh]", "Memory-time\n[GB·h]"),
        ("peak_rss_time[GBh]", "Peak RSS-\ntime [GB·h]"),
        ("io[GB]", "Total\nI/O [GB]"),
    ]
    metric_cols = [c for c, _ in metrics]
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
        1,
        len(machines),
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
                    angle,
                    r + 0.04,
                    _fmt(actual),
                    ha="center",
                    va="bottom",
                    size=7,
                    color="dimgrey",
                    clip_on=False,
                )

        ax.set_title(machine.capitalize(), pad=20)
        ax.legend(loc="upper right", bbox_to_anchor=(1.4, 1.15), title="Pipeline")

    fig.suptitle("Resource profile per pipeline (per-axis normalisation)", y=1.02)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"resource_radar.pdf"), dpi=300, bbox_inches="tight"
        )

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
    machines = sorted(trace_df["machine"].unique())
    pipelines = [p for p in pipeline_order if p in trace_df["pipeline"].unique()]

    df = trace_df[trace_df["pipeline"].isin(pipelines)].copy()
    df["io[GB]"] = df["read[GB]"] + df["write[GB]"]

    components = [
        ("cpu_usage_time[CPUh]", "CPU usage-time\n[CPU·h]", CPU_COLOR),
        ("mem_time[GBh]", "Memory-time\n[GB·h]", MEM_COLOR),
        ("io[GB]", "I/O\n[GB]", IO_COLOR),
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
    n_comp = len(components)
    bar_w = 0.22
    offsets = np.linspace(-(n_comp - 1) / 2 * bar_w, (n_comp - 1) / 2 * bar_w, n_comp)
    x = np.arange(n_pipes)

    fig, axes = plt.subplots(
        1, len(machines), figsize=(5 * len(machines), 4.5), sharey=True
    )
    if len(machines) == 1:
        axes = [axes]

    for ax, machine in zip(axes, machines):
        machine_pipes = [p for p in pipelines if (machine, p) in norm.index]
        xm = np.arange(len(machine_pipes))
        for i, (col, label, color) in enumerate(components):
            vals = [norm.loc[(machine, p), col] for p in machine_pipes]
            ax.bar(
                xm + offsets[i],
                vals,
                width=bar_w,
                color=color,
                alpha=0.85,
                label=label,
                edgecolor="white",
                linewidth=0.4,
            )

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
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"resource_profile.pdf"),
            dpi=300,
            bbox_inches="tight",
        )
    return fig


# ── Parallelism visualisations ───────────────────────────────────────────────


def _concurrent_profile(task_df: pd.DataFrame, col: str = "cpus", n_bins: int = 200):
    """Concurrent resource usage over normalised time for one pipeline replicate."""
    t0, t1 = task_df["start"].min(), task_df["complete"].max()
    if t1 <= t0:
        return np.linspace(0, 1, n_bins), np.zeros(n_bins)
    events = (
        pd.concat(
            [
                pd.DataFrame({"t": task_df["start"], "d": task_df[col]}),
                pd.DataFrame({"t": task_df["complete"], "d": -task_df[col]}),
            ]
        )
        .sort_values("t")
        .reset_index(drop=True)
    )
    events["v"] = events["d"].cumsum()
    norm_t = np.linspace(0, 1, n_bins)
    abs_t = t0 + norm_t * (t1 - t0)
    ev_t, ev_v = events["t"].values, events["v"].values
    vals = np.array(
        [ev_v[max(0, np.searchsorted(ev_t, t, side="right") - 1)] for t in abs_t]
    )
    return norm_t, vals


def _exact_time_weighted_mean(task_df: pd.DataFrame, col: str) -> float:
    """Exact time-weighted mean of `col` for one replicate (event-driven, not binned)."""
    events = (
        pd.concat(
            [
                pd.DataFrame({"t": task_df["start"], "d": task_df[col]}),
                pd.DataFrame({"t": task_df["complete"], "d": -task_df[col]}),
            ]
        )
        .sort_values("t")
        .reset_index(drop=True)
    )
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
    machines = sorted(raw_df["machine"].unique())
    machine_palette = {
        m: MACHINE_PALETTE.get(m.capitalize(), "#999999") for m in machines
    }

    df = raw_df.copy()
    if scale != 1.0:
        df = df.copy()
        df[col] = df[col] / scale

    fig, axes = plt.subplots(
        1, len(pipelines), figsize=(5 * len(pipelines), 4), sharey=shared_y
    )
    if len(pipelines) == 1:
        axes = [axes]

    for ax, pipeline in zip(axes, pipelines):
        for m_idx, machine in enumerate(machines):
            sub = df[(df["pipeline"] == pipeline) & (df["machine"] == machine)]
            if sub.empty:
                continue
            profiles = np.array(
                [
                    _concurrent_profile(sub[sub["replicate"] == r], col)[1]
                    for r in sub["replicate"].unique()
                ]
            )
            norm_t = np.linspace(0, 1, profiles.shape[1])
            color = machine_palette[machine]
            ax.plot(
                norm_t,
                profiles.mean(axis=0),
                color=color,
                linewidth=2,
                label=machine.capitalize(),
            )
            if show_range:
                ax.fill_between(
                    norm_t,
                    profiles.min(axis=0),
                    profiles.max(axis=0),
                    color=color,
                    alpha=0.15,
                )
            if annotate_means:
                mean_val = profiles.mean()
                ax.axhline(mean_val, color=color, linestyle=":", linewidth=1, alpha=0.7)
                # Stacked in the corner (not at the data y-position) so labels
                # don't collide when means fall close together, e.g. under shared_y.
                ax.annotate(
                    f"{machine.capitalize()}: {mean_val:.1f}",
                    xy=(0.98, 0.95 - 0.08 * m_idx),
                    xycoords="axes fraction",
                    color=color,
                    fontsize=9,
                    fontweight="bold",
                    va="top",
                    ha="right",
                    bbox=dict(
                        boxstyle="round,pad=0.15",
                        facecolor="white",
                        edgecolor="none",
                        alpha=0.75,
                    ),
                )
        ax.set_xlabel("Normalised time")
        ax.set_ylabel(ylabel or f"Concurrent {col}")
        ax.set_title(pipeline)
        if not shared_legend:
            # Mean labels are stacked in the upper-right corner; keep the legend
            # out of their way.
            ax.legend(title="Machine", loc="upper left" if annotate_means else "best")

    stat_desc = (
        "mean ± range across replicates" if show_range else "mean across replicates"
    )
    fig.suptitle(f"Concurrent {col} over pipeline runtime ({stat_desc})")
    if shared_legend:
        handles, labels = axes[0].get_legend_handles_labels()
        fig.legend(
            handles,
            labels,
            title="Machine",
            loc="center left",
            bbox_to_anchor=(1.0, 0.5),
        )
        fig.tight_layout(rect=(0, 0, 0.92, 1))
    else:
        fig.tight_layout()
    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"parallelism_timeline.pdf"),
            dpi=300,
            bbox_inches="tight",
        )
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

    machines = sorted(raw_df["machine"].unique())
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

    fig, axes = plt.subplots(
        1, len(pipelines), figsize=(5.5 * len(pipelines), 4.5), sharey=False
    )
    if len(pipelines) == 1:
        axes = [axes]

    for ax, pipeline in zip(axes, pipelines):
        for machine in machines:
            cfg = cfg_by_machine.get(machine)
            if cfg is None:
                continue
            threads = cfg["logical_cores"]
            tdp = cfg["tdp_per_core"]
            spline = spline_by_machine.get(machine)
            color = MACHINE_PALETTE.get(machine.capitalize(), "#999999")

            mdf = raw_df[
                (raw_df["machine"] == machine) & (raw_df["pipeline"] == pipeline)
            ].copy()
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

            norm_t = np.linspace(0, 1, len(profiles_tdp[0]))
            mean_tdp = np.mean(profiles_tdp, axis=0)
            mean_fit = np.mean(profiles_fit, axis=0)

            ax.plot(
                norm_t,
                mean_tdp,
                color=color,
                linewidth=1.8,
                linestyle="--",
                label=f"{machine.capitalize()} TDP",
            )
            ax.plot(
                norm_t,
                mean_fit,
                color=color,
                linewidth=1.8,
                linestyle="-",
                label=f"{machine.capitalize()} Turbostress spline",
            )
            if len(profiles_tdp) > 1:
                ax.fill_between(
                    norm_t,
                    np.min(profiles_tdp, axis=0),
                    np.max(profiles_tdp, axis=0),
                    color=color,
                    alpha=0.08,
                )

        ax.set_xlabel("Normalised time")
        ax.set_ylabel("Estimated CPU power [W]")
        ax.set_title(pipeline)
        ax.legend(title="Machine · model")

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"concurrent_cpu_power.pdf"),
            dpi=300,
            bbox_inches="tight",
        )
    return fig


def plot_cpus_and_power_timeline(
    raw_df: pd.DataFrame,
    machine: str,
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
    One figure per machine, one column per pipeline. Left axis always shows
    concurrent CPUs. Right axis (optional, show_power) shows estimated CPU
    power with proportional idle attribution (spline adjusted to remove
    unattributed idle).

    Parameters
    ----------
    show_power    : if False, omit the power axis/spline and only plot CPU usage
    annotate_mean : if True, draw a dotted guide line and label the overall
                     mean CPU usage in each subplot
    """
    from scipy.interpolate import CubicSpline

    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    mdf_all = raw_df[raw_df["machine"] == machine]
    pipelines = [p for p in pipeline_order if p in mdf_all["pipeline"].unique()]

    cfg_path = base_dir / machine / "machine_config.json"
    if not cfg_path.exists():
        return plt.figure()
    cfg = json.loads(cfg_path.read_text())
    threads = cfg["logical_cores"]
    tdp = cfg["tdp_per_core"]

    spline, idle_W = None, 0.0
    if show_power:
        _, ts_avg = _load_ts_points(machine, threads, ts_dir)
        if not ts_avg.empty:
            xs = ts_avg["n_cores"].values.astype(float)
            ys = ts_avg["total_power_mean"].values.astype(float)
            idle_W = float(ys[xs == 0][0]) if 0 in xs else float(ys.min())
            ys_prop = ys - idle_W + idle_W * (xs / threads)
            spline = CubicSpline(xs, ys_prop, extrapolate=True)

    color = MACHINE_PALETTE.get(machine.capitalize(), "#999999")
    n_cols = len(pipelines)

    # Pass 1: compute all profiles and find global y-limits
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
            global_pow_max = max(
                global_pow_max, max(np.max(p) for p in spline_profiles)
            )

    # Pass 2: plot with shared scales
    fig, axes = plt.subplots(
        1, n_cols, figsize=(5 * n_cols, 5), sharex=True, squeeze=False
    )

    cpu_label = (
        "CPUs used" if not show_power else "CPUs used / nf-co2footprint estimate [W]"
    )

    for col, pipeline in enumerate(pipelines):
        ax_cpu = axes[0][col]
        ax_pow = ax_cpu.twinx() if show_power else None

        if pipeline not in all_data:
            continue
        cpu_profiles, spline_profiles, exact_means = all_data[pipeline]

        norm_t = np.linspace(0, 1, len(cpu_profiles[0]))
        mean_cpus = np.mean(cpu_profiles, axis=0)

        ax_cpu.plot(norm_t, mean_cpus, color=color, linewidth=2, label=cpu_label)
        ax_cpu.fill_between(
            norm_t,
            np.min(cpu_profiles, axis=0),
            np.max(cpu_profiles, axis=0),
            color=color,
            alpha=0.12,
        )

        if annotate_mean:
            overall_mean = float(np.mean(exact_means))
            ax_cpu.axhline(
                overall_mean, color=color, linestyle="--", linewidth=1, alpha=0.6
            )
            ax_cpu.annotate(
                f"{overall_mean:.1f}",
                xy=(1.01, overall_mean),
                xycoords=("axes fraction", "data"),
                fontsize=9,
                color=color,
                fontweight="bold",
                va="center",
            )

        if show_power and spline_profiles:
            ax_pow.plot(
                norm_t,
                np.mean(spline_profiles, axis=0),
                color="#54A24B",
                linewidth=1.5,
                linestyle="-",
                label="Turbostress spline (prop. idle) [W]",
            )

        ax_cpu.set_ylim(0, global_cpu_max * 1.1)
        if show_power:
            ax_pow.set_ylim(0, global_cpu_max * 1.1 * tdp)
            ax_pow.grid(False)

        ax_cpu.set_axisbelow(True)

        ax_cpu.set_title(pipeline)
        if col == 0:
            ax_cpu.set_ylabel(
                "Concurrent CPUs" if show_power else "Concurrent CPU usage [cores]"
            )
        else:
            ax_cpu.tick_params(axis="y", left=False, labelleft=False)
        if show_power:
            if col == n_cols - 1:
                ax_pow.set_ylabel("Estimated power [W]")
            else:
                ax_pow.tick_params(axis="y", right=False, labelright=False)
        ax_cpu.set_xlabel("Normalised time")

        if col == 0 and show_power:
            lines_cpu, labels_cpu = ax_cpu.get_legend_handles_labels()
            lines_pow, labels_pow = ax_pow.get_legend_handles_labels()
            ax_cpu.legend(
                lines_cpu + lines_pow,
                labels_cpu + labels_pow,
                loc="upper right",
                fontsize=10,
            )

    if label is not None:
        axes[0][0].text(
            -0.12,
            1.08,
            label,
            transform=axes[0][0].transAxes,
            fontsize=18,
            fontweight="bold",
            va="bottom",
            ha="left",
        )
    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fname = (
            f"cpus_and_power_timeline_{machine}.pdf"
            if show_power
            else f"cpu_usage_timeline_{machine}.pdf"
        )
        fig.savefig(os.path.join(save_dir, fname), dpi=300, bbox_inches="tight")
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

    machines = sorted(raw_df["machine"].unique())
    pipelines = [p for p in pipeline_order if p in raw_df["pipeline"].unique()]

    fig, axes = plt.subplots(
        1, len(machines), figsize=(5.5 * len(machines), 4.5), sharey=False
    )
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
                cores = rep["cores"].values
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
            ax.plot(x_grid, mean_density, label=pipeline, color=color, linewidth=1.8)
            if len(rep_densities) > 1:
                ax.fill_between(
                    x_grid,
                    np.min(rep_densities, axis=0),
                    np.max(rep_densities, axis=0),
                    color=color,
                    alpha=0.15,
                )

        ax.set_xlabel("CPU cores used per task")
        ax.set_ylabel("Runtime-weighted density")
        ax.set_title(machine.capitalize())
        ax.legend(title="Pipeline")

    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"task_cpu_distribution.pdf"),
            dpi=300,
            bbox_inches="tight",
        )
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
    Two-panel shared-x plot: concurrent CPU utilisation (%cpu/100, top) and
    concurrent allocated memory [GB] (bottom) over normalised time for
    1 / 2 / 3 concurrent instances. Concurrent replicates are grouped by
    start-time proximity and tasks pooled so _concurrent_profile sums across
    all simultaneous instances. Shaded band = min–max across groups.
    """
    df = raw_df[
        (raw_df["machine"] == machine)
        & (raw_df["pipeline"] == pipeline)
        & (raw_df["run"].isin(runs))
    ].copy()
    df["cpu_cores"] = df["%cpu"] / 100
    df["mem_gb"] = df["memory"] / 1e9
    df["rss_gb"] = df["peak_rss"] / 1e9

    def _group_concurrent(run_df):
        rep_starts = run_df.groupby("replicate")["start"].min().sort_values()
        groups, cur = [], [rep_starts.index[0]]
        for rep, t in rep_starts.iloc[1:].items():
            if t - rep_starts[cur[-1]] < 5 * 60 * 1000:
                cur.append(rep)
            else:
                groups.append(cur)
                cur = [rep]
        groups.append(cur)
        return groups

    run_palette = {
        "standard": "#4C78A8",
        "parallel-2": "#F58518",
        "parallel-3": "#54A24B",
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

        cpu_profiles, mem_profiles, rss_profiles = [], [], []
        for group in groups:
            tasks = rdf[rdf["replicate"].isin(group)]
            _, cpus = _concurrent_profile(tasks, col="cpu_cores")
            _, mems = _concurrent_profile(tasks, col="mem_gb")
            _, rsss = _concurrent_profile(tasks, col="rss_gb")
            cpu_profiles.append(cpus)
            mem_profiles.append(mems)
            rss_profiles.append(rsss)

        norm_t = np.linspace(0, 1, len(cpu_profiles[0]))

        for ax, profiles in [
            (ax_cpu, cpu_profiles),
            (ax_mem, mem_profiles),
            (ax_rss, rss_profiles),
        ]:
            ax.plot(
                norm_t, np.mean(profiles, axis=0), color=color, linewidth=2, label=label
            )
            ax.fill_between(
                norm_t,
                np.min(profiles, axis=0),
                np.max(profiles, axis=0),
                color=color,
                alpha=0.12,
            )

    ax_cpu.set_ylabel("Concurrent CPUs\n(%cpu / 100)")
    ax_cpu.legend(title="Concurrent runs")
    ax_mem.set_ylabel("Concurrent allocated\nmemory [GB]")
    ax_rss.set_ylabel("Concurrent peak\nRSS [GB]")
    ax_rss.set_xlabel("Normalised time")
    fig.suptitle(
        f"{pipeline.capitalize()} on {machine.capitalize()} — concurrent resource usage"
    )
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"parallel_cpu_timeline_{machine}.pdf"),
            dpi=300,
            bbox_inches="tight",
        )
    return fig


def plot_parallel_estimation_errors(
    energy_df: pd.DataFrame,
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Two-panel figure showing how plugin estimation error improves with parallelism.
    Left:  Plugin CPU [Wh] vs. RAPL total (workflow + baseline).
    Right: Plugin total CPU+memory [Wh] vs. Wattmeter total (workflow + baseline).
    Each point is one replicate; mean ± SD errorbar + connected line overlaid.
    Improvement factor relative to single instance annotated at n=2 and n=3.
    """
    df = energy_df[energy_df["run"].isin(runs)].copy()
    df["RAPL_total[Wh]"] = df["RAPL_workflow[Wh]"] + df["RAPL_baseline[Wh]"]
    df["Plugin_total[Wh]"] = df["Plugin_CPU[Wh]"] + df["Plugin_memory[Wh]"]
    df["Wattmeter_total[Wh]"] = (
        df["Wattmeter_workflow[Wh]"] + df["Wattmeter_baseline[Wh]"]
    )
    df["err_cpu_rapl[%]"] = (
        100 * (df["Plugin_CPU[Wh]"] - df["RAPL_total[Wh]"]) / df["RAPL_total[Wh]"]
    )
    df["err_total_wm[%]"] = (
        100
        * (df["Plugin_total[Wh]"] - df["Wattmeter_total[Wh]"])
        / df["Wattmeter_total[Wh]"]
    )
    df = df.sort_values("num_parallel")

    series = [
        ("err_cpu_rapl[%]", "Plugin CPU vs. RAPL-pkg-total", "#E45756", -0.15),
        ("err_total_wm[%]", "Plugin (CPU+mem) vs. Wattmeter total", "#4C78A8", 0.15),
    ]
    x_vals = sorted(df["num_parallel"].unique())
    x_map = {v: i for i, v in enumerate(x_vals)}

    fig, ax = plt.subplots(figsize=(6, 4.5))
    rng = np.random.default_rng(42)

    for col, label, color, x_offset in series:
        means = []
        for np_val in x_vals:
            sub = df[df["num_parallel"] == np_val][col].dropna()
            xi = x_map[np_val]
            ax.scatter(
                xi + rng.uniform(-0.10, 0.10, len(sub)),
                sub,
                color=color,
                edgecolor="white",
                linewidth=0.4,
                s=30,
                alpha=0.7,
                zorder=3,
            )
            mean, std = sub.mean(), sub.std(ddof=1)
            ax.errorbar(
                xi + x_offset,
                mean,
                yerr=std,
                fmt=".",
                color=color,
                capsize=4,
                capthick=1.5,
                markersize=9,
                markeredgecolor="black",
                markeredgewidth=0.5,
                zorder=4,
            )
            means.append(mean)

        ax.plot(
            [x_map[v] + x_offset for v in x_vals],
            means,
            color=color,
            linewidth=1.5,
            label=label,
            zorder=2,
        )

        # Annotate improvement factor relative to n=1
        base = abs(means[0])
        for np_val, mean in zip(x_vals[1:], means[1:]):
            xi = x_map[np_val]
            factor = base / abs(mean) if abs(mean) > 0.5 else float("inf")
            annotation = f"{factor:.1f}×" if factor < 50 else "≈0"
            dy = -14 if color == "#4C78A8" else 16
            ax.annotate(
                annotation,
                xy=(xi + x_offset, mean),
                xytext=(6, dy),
                textcoords="offset points",
                fontsize=8,
                color=color,
                fontweight="bold",
                va="center",
            )

    ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax.set_xticks(range(len(x_vals)))
    ax.set_xticklabels([str(v) for v in x_vals])
    ax.set_xlabel("Concurrent taxprofiler instances")
    ax.set_ylabel("Signed error [%]")
    if title is not None:
        ax.set_title(title)
    ax.legend(loc="lower right")
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"parallel_estimation_errors.pdf"),
            dpi=300,
            bbox_inches="tight",
        )
    return fig


def plot_parallel_combined(
    energy_df: pd.DataFrame,
    raw_df: pd.DataFrame,
    machine: str = "ramses",
    pipeline: str = "taxprofiler",
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    version: str = "4.1",
    idle_scale_col: str = "cpu_usage_concurrent[CPUs]",
    save: bool = False,
    save_dir: str = "out/plots",
    save_name: str = "parallel_combined",
) -> plt.Figure:
    """
    Side-by-side figure:
      (a) Plugin estimation error vs. concurrent instances
      (b) Concurrent CPU / RSS timeline (2-panel)

    `idle_scale_col` selects which trace column scales RAPL's idle baseline for
    the proportional reference: "cpu_usage_concurrent[CPUs]" (measured usage,
    the default, matching the plugin's own convention) or "cpus_concurrent"
    (allocated cores, matching the Ichnos-slope + allocated-idle hybrid model).
    """
    fig = plt.figure(figsize=(14, 4))
    gs = fig.add_gridspec(1, 2, wspace=0.35)
    ax_err = fig.add_subplot(gs[0, 0])
    ax_cpu = fig.add_subplot(gs[0, 1])

    # --- (a) estimation errors ---
    df_e = energy_df[energy_df["run"].isin(runs)].copy()
    df_e["RAPL_total[Wh]"] = df_e["RAPL_workflow[Wh]"] + df_e["RAPL_baseline[Wh]"]
    df_e["err_cpu_rapl[%]"] = (
        100 * (df_e["Plugin_CPU[Wh]"] - df_e["RAPL_total[Wh]"]) / df_e["RAPL_total[Wh]"]
    )

    # Proportional idle: use the same cpu_usage_concurrent[CPUs] as the tables
    # (loaded from summary_execution_trace_runs.tsv, consistent with build_parallel_table)
    total_cores = MACHINE_CORES[machine]
    scale_map = {}
    usage_scale_map = {}
    for run in runs:
        tsv = os.path.join(
            "out",
            "measurements",
            machine,
            version,
            run,
            "summaries",
            "summary_execution_trace_runs.tsv",
        )
        if not os.path.exists(tsv):
            continue
        tdf = pd.read_csv(tsv, sep="\t")
        tdf = tdf[tdf["pipeline"] == pipeline]
        if tdf.empty:
            continue
        scale_map[run] = tdf[idle_scale_col].mean() / total_cores
        # Panel (b)'s annotated mean always reflects measured usage (matching the
        # plotted CPU timeline itself), independent of which scale idle_scale_col
        # selects for the RAPL-pkg-prop reference in panel (a).
        usage_scale_map[run] = tdf["cpu_usage_concurrent[CPUs]"].mean() / total_cores

    df_e["idle_scale"] = df_e["run"].map(scale_map)
    df_e["RAPL_proportional[Wh]"] = (
        df_e["RAPL_workflow[Wh]"] + df_e["RAPL_baseline[Wh]"] * df_e["idle_scale"]
    )
    df_e["err_cpu_rapl_prop[%]"] = (
        100
        * (df_e["Plugin_CPU[Wh]"] - df_e["RAPL_proportional[Wh]"])
        / df_e["RAPL_proportional[Wh]"]
    )

    df_e = df_e.sort_values("num_parallel")

    series_e = [
        ("err_cpu_rapl[%]", "Plugin CPU vs. RAPL-pkg-total", "#E45756", -0.10, 16),
        ("err_cpu_rapl_prop[%]", "Plugin CPU vs. RAPL-pkg-prop.", "#9B59B6", 0.10, -14),
    ]
    x_vals = sorted(df_e["num_parallel"].unique())
    x_map = {v: i for i, v in enumerate(x_vals)}
    rng = np.random.default_rng(42)

    for col, label, color, x_offset, dy in series_e:
        means = []
        for np_val in x_vals:
            sub = df_e[df_e["num_parallel"] == np_val][col].dropna()
            xi = x_map[np_val]
            ax_err.scatter(
                xi + rng.uniform(-0.10, 0.10, len(sub)),
                sub,
                color=color,
                edgecolor="white",
                linewidth=0.4,
                s=30,
                alpha=0.7,
                zorder=3,
            )
            mean, std = sub.mean(), sub.std(ddof=1)
            ax_err.errorbar(
                xi + x_offset,
                mean,
                yerr=std,
                fmt=".",
                color=color,
                capsize=4,
                capthick=1.5,
                markersize=9,
                markeredgecolor="black",
                markeredgewidth=0.5,
                zorder=4,
            )
            means.append(mean)
        ax_err.plot(
            [x_map[v] + x_offset for v in x_vals],
            means,
            color=color,
            linewidth=1.5,
            label=label,
            zorder=2,
        )
        base = abs(means[0])
        for np_val, mean in zip(x_vals[1:], means[1:]):
            xi = x_map[np_val]
            factor = base / abs(mean) if abs(mean) > 0.5 else float("inf")
            annotation = f"{factor:.1f}×" if factor < 50 else "≈0"
            ax_err.annotate(
                annotation,
                xy=(xi + x_offset, mean),
                xytext=(6, dy),
                textcoords="offset points",
                fontsize=8,
                color=color,
                fontweight="bold",
                va="center",
            )

    ax_err.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax_err.set_xticks(range(len(x_vals)))
    ax_err.set_xticklabels([str(v) for v in x_vals])
    ax_err.set_xlabel("Concurrent taxprofiler instances")
    ax_err.set_ylabel("Signed error [%]")
    ax_err.legend(loc="lower right")

    # --- (b) CPU timeline ---
    df_r = raw_df[
        (raw_df["machine"] == machine)
        & (raw_df["pipeline"] == pipeline)
        & (raw_df["run"].isin(runs))
    ].copy()
    df_r["cpu_cores"] = df_r["%cpu"] / 100

    def _group_concurrent(run_df):
        rep_starts = run_df.groupby("replicate")["start"].min().sort_values()
        groups, cur = [], [rep_starts.index[0]]
        for rep, t in rep_starts.iloc[1:].items():
            if t - rep_starts[cur[-1]] < 5 * 60 * 1000:
                cur.append(rep)
            else:
                groups.append(cur)
                cur = [rep]
        groups.append(cur)
        return groups

    run_palette = {
        "standard": "#4C78A8",
        "parallel-2": "#F58518",
        "parallel-3": "#54A24B",
    }
    for run in runs:
        rdf = df_r[df_r["run"] == run]
        if rdf.empty:
            continue
        color = run_palette.get(run, "#999")
        groups = _group_concurrent(rdf)
        n_instances = len(groups[0])
        label = f"{n_instances} instance{'s' if n_instances > 1 else ''}"

        cpu_profiles = []
        for group in groups:
            tasks = rdf[rdf["replicate"].isin(group)]
            _, cpus = _concurrent_profile(tasks, col="cpu_cores")
            cpu_profiles.append(cpus)

        norm_t = np.linspace(0, 1, len(cpu_profiles[0]))
        mean_profile = np.mean(cpu_profiles, axis=0)
        ax_cpu.plot(norm_t, mean_profile, color=color, linewidth=2, label=label)
        ax_cpu.fill_between(
            norm_t,
            np.min(cpu_profiles, axis=0),
            np.max(cpu_profiles, axis=0),
            color=color,
            alpha=0.12,
        )

        mean_cpus = usage_scale_map.get(run, float(mean_profile.mean())) * total_cores
        ax_cpu.axhline(mean_cpus, color=color, linestyle="--", linewidth=1, alpha=0.6)
        ax_cpu.annotate(
            f"{mean_cpus:.1f}",
            xy=(1.01, mean_cpus),
            xycoords=("axes fraction", "data"),
            fontsize=9,
            color=color,
            fontweight="bold",
            va="center",
        )

    ax_cpu.set_ylabel("Concurrent CPU usage [cores]")
    ax_cpu.set_xlabel("Normalised time")
    ax_cpu.legend(title="Concurrent runs")

    # subplot labels
    for ax, lbl in [(ax_err, "(a)"), (ax_cpu, "(b)")]:
        ax.text(
            -0.02,
            1.02,
            lbl,
            transform=ax.transAxes,
            fontsize=13,
            fontweight="bold",
            va="bottom",
            ha="left",
        )

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"{save_name}.pdf"), dpi=300, bbox_inches="tight"
        )
    return fig


def plot_parallel_energy_scaling(
    energy_df: pd.DataFrame,
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Plugin CPU estimate vs. total RAPL energy across concurrent run counts.
    Both series as absolute Wh: replicate dots + connected means.
    Makes visible that Plugin scales faster than RAPL (idle double-counting)
    and that the gap grows but at a decreasing rate.
    """
    df = energy_df[energy_df["run"].isin(runs)].copy()
    df["RAPL_total[Wh]"] = df["RAPL_workflow[Wh]"] + df["RAPL_baseline[Wh]"]
    df = df.sort_values("num_parallel")

    series = {
        "Plugin CPU": ("Plugin_CPU[Wh]", "#E45756"),
        "RAPL-pkg-total": ("RAPL_total[Wh]", "#4C78A8"),
    }

    x_vals = sorted(df["num_parallel"].unique())
    x_map = {v: i for i, v in enumerate(x_vals)}

    fig, ax = plt.subplots(figsize=(5, 4.5))
    rng = np.random.default_rng(42)

    for label, (col, color) in series.items():
        means, xs = [], []
        for np_val in x_vals:
            sub = df[df["num_parallel"] == np_val]
            xi = x_map[np_val]
            jitter = rng.uniform(-0.12, 0.12, len(sub))
            ax.scatter(
                xi + jitter,
                sub[col],
                color=color,
                edgecolor="white",
                linewidth=0.4,
                s=30,
                alpha=0.7,
                zorder=3,
            )
            means.append(sub[col].mean())
            xs.append(xi)
        ax.plot(
            xs,
            means,
            color=color,
            linewidth=2,
            marker="o",
            markersize=7,
            markeredgecolor="white",
            markeredgewidth=0.8,
            label=label,
            zorder=4,
        )
        # Dashed linear reference: N × single-instance mean
        base = means[0]
        linear = [base * np_val for np_val in x_vals]
        ax.plot(
            xs, linear, color=color, linewidth=1, linestyle="--", alpha=0.5, zorder=2
        )
        # Annotate each point with its multiplier relative to single instance
        for xi, mean, np_val in zip(xs[1:], means[1:], x_vals[1:]):
            dy = 20 if np_val == 2 else 0
            ax.annotate(
                f"{mean / base:.2f}×",
                xy=(xi, mean),
                xytext=(8, dy),
                textcoords="offset points",
                color=color,
                fontweight="bold",
                va="center",
            )

    ax.set_xticks(range(len(x_vals)))
    ax.set_xticklabels([str(v) for v in x_vals])
    ax.set_xlabel("Concurrent taxprofiler instances")
    ax.set_ylabel("Energy [Wh]")
    if title is not None:
        ax.set_title(title)
    legend_extra = plt.Line2D(
        [0],
        [0],
        color="0.5",
        linewidth=1,
        linestyle="--",
        alpha=0.7,
        label="Expected linear",
    )
    handles, labels = ax.get_legend_handles_labels()
    ax.legend(handles + [legend_extra], labels + ["Expected linear"])
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"parallel_energy_scaling.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

    return fig


def plot_parallel_memory_scaling(
    energy_df: pd.DataFrame,
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Plugin memory energy across concurrent run counts with expected linear
    scaling as a dashed reference line (N × single-instance mean).
    """
    df = energy_df[energy_df["run"].isin(runs)].copy()
    df = df.sort_values("num_parallel")

    x_vals = sorted(df["num_parallel"].unique())
    x_map = {v: i for i, v in enumerate(x_vals)}
    baseline = df[df["num_parallel"] == 1]["Plugin_memory[Wh]"].mean()
    color = "#B07AA1"

    fig, ax = plt.subplots(figsize=(5, 4.5))
    rng = np.random.default_rng(42)
    means = []

    for np_val in x_vals:
        sub = df[df["num_parallel"] == np_val]
        xi = x_map[np_val]
        jitter = rng.uniform(-0.12, 0.12, len(sub))
        ax.scatter(
            xi + jitter,
            sub["Plugin_memory[Wh]"],
            color=color,
            edgecolor="white",
            linewidth=0.4,
            s=30,
            alpha=0.7,
            zorder=3,
        )
        means.append(sub["Plugin_memory[Wh]"].mean())

    ax.plot(
        range(len(x_vals)),
        means,
        color=color,
        linewidth=2,
        marker="o",
        markersize=7,
        markeredgecolor="white",
        markeredgewidth=0.8,
        label="Plugin memory",
        zorder=4,
    )

    # Expected linear scaling reference
    linear_ref = [baseline * v for v in x_vals]
    ax.plot(
        range(len(x_vals)),
        linear_ref,
        color="0.4",
        linewidth=1.5,
        linestyle="--",
        label="Expected (linear)",
        zorder=2,
    )

    ax.set_xticks(range(len(x_vals)))
    ax.set_xticklabels([str(v) for v in x_vals])
    ax.set_xlabel("Concurrent taxprofiler instances")
    ax.set_ylabel("Plugin memory energy [Wh]")
    if title is not None:
        ax.set_title(title)
    ax.legend()
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"parallel_memory_scaling.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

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
    df["error[%]"] = (
        100 * (df["Plugin_CPU[Wh]"] - df["RAPL_total[Wh]"]) / df["RAPL_total[Wh]"]
    )
    df = df.sort_values("num_parallel")
    df["run"] = pd.Categorical(df["run"], categories=runs, ordered=True)

    color = "#4C78A8"
    fig, ax = plt.subplots(figsize=(5, 4.5))

    for i, run in enumerate(runs):
        sub = df[df["run"] == run]
        if sub.empty:
            continue
        jitter = np.random.default_rng(42).uniform(-0.12, 0.12, len(sub))
        ax.scatter(
            i + jitter,
            sub["error[%]"],
            color=color,
            edgecolor="white",
            linewidth=0.4,
            s=30,
            alpha=0.7,
            zorder=3,
        )
        mean = sub["error[%]"].mean()
        std = sub["error[%]"].std(ddof=1)
        ax.errorbar(
            i - 0.22,
            mean,
            yerr=std,
            fmt=".",
            color=color,
            capsize=4,
            capthick=1.5,
            markersize=9,
            markeredgecolor="black",
            markeredgewidth=0.5,
            zorder=4,
        )

    means = [
        df[df["run"] == r]["error[%]"].mean()
        for r in runs
        if not df[df["run"] == r].empty
    ]
    x_means = [i - 0.22 for i, r in enumerate(runs) if not df[df["run"] == r].empty]
    ax.plot(x_means, means, color=color, linewidth=1.2, zorder=2)

    ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax.set_xticks(range(len(runs)))
    ax.set_xticklabels(
        [
            str(df[df["run"] == r]["num_parallel"].iloc[0])
            for r in runs
            if not df[df["run"] == r].empty
        ]
    )
    ax.set_xlabel("Concurrent taxprofiler instances")
    ax.set_ylabel("Plugin CPU error vs. RAPL-pkg-total [%]")
    if title is not None:
        ax.set_title(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"parallel_cpu_vs_rapl.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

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
    plot_df = error_df[
        error_df["reference"].isin(["Wattmeter (workflow)", "Wattmeter (total)"])
    ].copy()
    plot_df = plot_df[plot_df["run"].isin(runs)].sort_values(
        "num_parallel", ascending=True
    )
    plot_df["run"] = pd.Categorical(plot_df["run"], categories=runs)

    methods = plot_df["method"].unique()
    fig, axes = plt.subplots(
        nrows=1,
        ncols=len(methods),
        figsize=(7 * len(methods), 5),
        sharey=False,
        squeeze=False,
    )
    axes = axes[0]

    for ax, method in zip(axes, methods):
        data = plot_df[plot_df["method"] == method]

        pipelines_in_data = sorted(data["pipeline"].unique())
        references_in_data = sorted(data["reference"].unique())
        for pipe, reference in product(pipelines_in_data, references_in_data):
            pipe_data = data[
                (data["pipeline"] == pipe) & (data["reference"] == reference)
            ]
            if pipe_data.empty:
                continue
            x_base = np.array([list(runs).index(r) for r in pipe_data["run"]])
            jitter = np.random.default_rng(42).uniform(-0.18, 0.18, len(pipe_data))
            x_pos = x_base + jitter
            marker = pipeline_markers.get(pipe, "O")
            color = REF_PALETTE.get(reference, "#333333")
            ax.scatter(
                x_pos,
                pipe_data["signed_error"] * 100,
                color=color,
                marker=marker,
                edgecolor="black",
                linewidth=0.3,
                s=25,
                alpha=0.55,
                label=pipe,
                zorder=3,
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
                    x_pos,
                    mean,
                    yerr=std,
                    fmt=".",
                    color=REF_PALETTE[ref],
                    capsize=4,
                    capthick=1.5,
                    markersize=8,
                    markeredgecolor="black",
                    markeredgewidth=0.5,
                    zorder=4,
                )
            ax.plot(x_positions, mapes, color=REF_PALETTE[ref])

        ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
        ax.set_xlabel("Number of parallel runs")
        ax.set_ylabel("Percentage error [%]")
        ax.set_xticks(range(len(runs)))
        ax.set_xticklabels(
            [plot_df[plot_df["run"] == run]["num_parallel"].values[0] for run in runs]
        )

        if len(pipelines_in_data) > 1:
            pipe_patches = [
                Line2D(
                    [0],
                    [0],
                    color="#ffffff",
                    markerfacecolor="#333333",
                    marker=pipeline_markers.get(pipeline, "O"),
                    label=pipeline,
                )
                for pipeline in pipelines_in_data
            ]
            pipeline_legend = ax.legend(
                handles=pipe_patches,
                title="Pipeline",
                frameon=True,
                loc="upper left",
                bbox_to_anchor=(0.2, 1),
            )
            ax.add_artist(pipeline_legend)

        ref_patches = [Patch(color=REF_PALETTE[r], label=r) for r in references_in_data]
        leg2 = ax.legend(
            handles=ref_patches,
            title="Reference",
            frameon=True,
            loc="upper left",
            bbox_to_anchor=(0, 1),
        )
        ax.add_artist(leg2)

    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"percentage_errors.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

    return fig


def plot_overall_percentage_errors(
    error_df: pd.DataFrame,
    pipelines: list[str] = ["detaxizer", "taxprofiler", "rnaseq"],
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Percentage-error box/dot plot per pipeline, faceted by method (columns)
    and machine (rows). All machines present in error_df are shown.
    """
    plot_df = error_df[
        error_df["reference"].isin(["Wattmeter (workflow)", "Wattmeter (total)"])
    ].copy()
    plot_df["pipeline"] = pd.Categorical(plot_df["pipeline"], categories=pipelines)

    machines = sorted(plot_df["machine"].unique())
    methods = sorted(plot_df["method"].unique())
    pipelines = [p for p in pipelines if p in plot_df["pipeline"].unique()]

    fig, axes = plt.subplots(
        nrows=len(methods),
        ncols=len(machines),
        figsize=(5.5 * len(machines), 4.5 * len(methods)),
        sharey="row",
        squeeze=False,
    )

    for row, method in enumerate(methods):
        for col, machine in enumerate(machines):
            ax = axes[row][col]
            data = plot_df[
                (plot_df["machine"] == machine) & (plot_df["method"] == method)
            ]
            machine_pipes = [p for p in pipelines if p in data["pipeline"].unique()]

            references_in_data = sorted(data["reference"].unique())
            for reference, pipeline in product(references_in_data, machine_pipes):
                prd = data[
                    (data["pipeline"] == pipeline) & (data["reference"] == reference)
                ]
                if prd.empty:
                    continue

                x_base = np.array(
                    [machine_pipes.index(pipeline) for _ in range(len(prd))]
                )
                jitter = np.random.default_rng(42).uniform(-0.18, 0.18, len(x_base))
                color = REF_PALETTE.get(reference, "#333333")
                errors = prd["signed_error"] * 100
                ax.scatter(
                    x_base + jitter,
                    errors,
                    color=color,
                    edgecolor="black",
                    linewidth=0.3,
                    s=25,
                    alpha=0.55,
                    zorder=3,
                )
                box_ax = ax.boxplot(
                    errors, positions=[x_base[0]], patch_artist=True, showfliers=False
                )
                for box, median in zip(box_ax["boxes"], box_ax["medians"]):
                    box.set(alpha=0.5, facecolor=color)
                    median.set_color("black")

            ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
            ax.set_xticks(range(len(machine_pipes)))
            ax.set_xticklabels(machine_pipes, rotation=0, ha="center")

            if row == 0:
                ax.set_title(machine.capitalize())
            if col == 0:
                ax.set_ylabel(f"{method}\nPercentage error [%]")

            if row == 0 and col == len(machines) - 1:
                ref_patches = [
                    Patch(color=REF_PALETTE[r], label=r) for r in references_in_data
                ]
                ax.legend(
                    handles=ref_patches,
                    title="Reference",
                    loc="upper right",
                )

    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"overall_percentage_errors.pdf"),
            dpi=300,
            bbox_inches="tight",
        )

    return fig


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


def plot_combined_report(path_left, path_right, output_path=None):
    """
    Create 2x2 grid of CI and memory optimization plots using Plotly.

      Row 0 ─ CI plots (dual y-axis: CI left, energy right)
      Row 1 ─ Memory plots (single y-axis, allocated + hypothetical)

    Shared x-axis across all 4 cells.
    y-axes sync: both datasets share the same scale per row.
    """

    with open(path_left) as f:
        data_left = json.load(f)
    with open(path_right) as f:
        data_right = json.load(f)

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
