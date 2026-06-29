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
}
sns.set_theme(palette="Set2", color_codes=True, rc=rc_params)

# ── Unified color palette ─────────────────────────────────────────────────────
METHOD_COLOR = {
    "RAPL":                  "#4C78A8",
    "Wattmeter":             "#4C566A",
    "Plugin (post-run TDP)": "#F58518",
    "Plugin session":        "#54A24B",
}

CPU_COLOR     = "#E45756"
MEM_COLOR     = "#72B7B2"
IO_COLOR      = "#B07AA1"
PLUGIN_COLOR  = METHOD_COLOR["Plugin (post-run TDP)"]
SESSION_COLOR = METHOD_COLOR["Plugin session"]

MODEL_COLOR = {
    "TDP":                          "#F58518",
    "Linear fit":                   "#E45756",
    "Linear fit (nf-co2footprint)": "#E45756",
    "Static-to-TDP":                "#54A24B",
    "Ichnos (baseline)":            "#9B59B6",
    "Ichnos (min-max)":             "#1ABC9C",
    "Ichnos (linear)":              "#2980B9",
}
MODEL_ORDER = ["TDP", "Linear fit", "Static-to-TDP", "Ichnos (baseline)", "Ichnos (min-max)", "Ichnos (linear)"]

# Used in percentage-error plots (reference = what you compare against)
REF_PALETTE = {
    "Wattmeter (workflow)": "#72829A",
    "Wattmeter (total)":    METHOD_COLOR["Wattmeter"],
}

PIPELINE_PALETTE = {
    "detaxizer":  "#e7298a",
    "taxprofiler": "#7570b3",
    "rnaseq":     "#d95f02",
    "demo":       "#1b9e77",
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


def _energy_legend(fig, has_session):
    """Build grouped legend for energy component plots."""
    _H = lambda lbl: mpatches.Patch(facecolor="none", edgecolor="none", label=lbl)

    def _patch(fc, alpha, lbl, hatch=None):
        return mpatches.Patch(facecolor=fc, alpha=alpha, edgecolor="white",
                              linewidth=0.4, hatch=hatch, label=lbl)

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

    leg = fig.legend(handles=handles, title="Method / component",
                     bbox_to_anchor=(1.01, 0.95), loc="upper left", handlelength=1.5)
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

    has_session  = "Session_CPU[Wh]" in acc.columns and acc["Session_CPU[Wh]"].notna().any()
    has_rapl_mem = "RAPL_memory_workflow[Wh]" in acc.columns and acc["RAPL_memory_workflow[Wh]"].notna().any()

    def _rapl_segments(mdf):
        if has_rapl_mem and "RAPL_memory_workflow[Wh]" in mdf.columns and mdf["RAPL_memory_workflow[Wh]"].notna().any():
            return [
                ("RAPL_CPU_workflow[Wh]",    1.00, None),
                ("RAPL_CPU_baseline[Wh]",    0.30, None),
                ("RAPL_memory_workflow[Wh]", 1.00, "////"),
                ("RAPL_memory_baseline[Wh]", 0.30, "////"),
            ]
        return [
            ("RAPL_workflow[Wh]", 1.00, None),
            ("RAPL_baseline[Wh]", 0.30, None),
        ]

    def _bar_groups(mdf):
        groups = [
            {"label": "RAPL",           "color": METHOD_COLOR["RAPL"],      "segments": _rapl_segments(mdf)},
            {"label": "Wattmeter",      "color": METHOD_COLOR["Wattmeter"], "segments": [
                ("Wattmeter_workflow[Wh]", 1.00, None),
                ("Wattmeter_baseline[Wh]", 0.30, None),
            ]},
            {"label": "Plugin workflow", "color": PLUGIN_COLOR, "segments": [
                ("Plugin_CPU[Wh]",    0.85, None),
                ("Plugin_memory[Wh]", 0.85, "////"),
            ]},
        ]
        if has_session:
            groups.append({"label": "Plugin session", "color": SESSION_COLOR, "segments": [
                ("Session_CPU[Wh]",    0.85, None),
                ("Session_memory[Wh]", 0.85, "////"),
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
        return mpatches.Patch(facecolor=fc, alpha=alpha, edgecolor="white",
                              linewidth=0.4, hatch=hatch, label=lbl)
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
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"energy_components.png"), dpi=300, bbox_inches="tight")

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
        "RAPL_baseline[Wh]", "RAPL_CPU_baseline[Wh]",
        "Wattmeter_baseline[Wh]",
    ]
    mem_baseline_cols = [
        "RAPL_memory_baseline[Wh]",
    ]

    fracs = (
        trace_df.groupby(["machine", "pipeline"], observed=True)
        .agg(cpu_concurrent=("cpu_usage_concurrent[CPUs]", "mean"),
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
        save=False,
        save_dir=save_dir,
    )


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
        {"label": "RAPL",            "color": METHOD_COLOR["RAPL"],      "segments": [
            ("RAPL_workflow[Wh]",  1.00, None),
            ("RAPL_baseline[Wh]",  0.30, None),
        ]},
        {"label": "Wattmeter",       "color": METHOD_COLOR["Wattmeter"], "segments": [
            ("Wattmeter_workflow[Wh]",  1.00, None),
            ("Wattmeter_baseline[Wh]",  0.30, None),
        ]},
        {"label": "Plugin workflow",  "color": PLUGIN_COLOR,             "segments": [
            ("Plugin_CPU[Wh]",    0.85, None),
            ("Plugin_memory[Wh]", 0.85, "////"),
        ]},
    ]
    if has_session:
        bar_groups.append({"label": "Plugin session", "color": SESSION_COLOR, "segments": [
            ("Session_CPU[Wh]",    0.85, None),
            ("Session_memory[Wh]", 0.85, "////"),
        ]})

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
        fig.savefig(os.path.join(save_dir, f"parallel_energy_{machine}.png"), dpi=300, bbox_inches="tight")

    return fig


# ── Model comparison plots ────────────────────────────────────────────────────

def _error_boxplot(ax, df, error_col, y_col, hue_col, hue_order, palette, ref_label):
    plot_df = df.dropna(subset=[error_col]).copy()
    sns.boxplot(
        data=plot_df, x=error_col, y=y_col, hue=hue_col,
        palette=palette, hue_order=hue_order, orient="h",
        dodge=True, width=0.6, fliersize=0, linewidth=1, legend=False, ax=ax,
    )
    sns.stripplot(
        data=plot_df, x=error_col, y=y_col, hue=hue_col,
        palette=palette, hue_order=hue_order, orient="h",
        dodge=True, jitter=0.15, size=5, alpha=0.7,
        linewidth=0.3, edgecolor="white", legend=False, ax=ax,
    )
    ax.axvline(0, color="0.3", linewidth=1, linestyle="--")
    ax.set_xlabel(f"Signed error vs. {ref_label} [%]")
    ax.set_title(f"vs. {ref_label}")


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
    present_models = [m for m in MODEL_ORDER if m in model_acc["model"].astype(str).values]
    n_pipes = max(
        len([p for p in pipeline_order if p in model_acc[model_acc["machine"]==m]["pipeline"].astype(str).values])
        for m in machines
    )
    row_h = max(3.5, n_pipes * len(present_models) * 0.38 + 1.2)

    rapl_col = "error_vs_rapl_combined[%]" if "error_vs_rapl_combined[%]" in model_acc.columns and model_acc["error_vs_rapl_combined[%]"].notna().any() else "error_vs_rapl[%]"
    references = [
        (rapl_col,               "Total vs. RAPL (pkg + memory)"),
        ("error_vs_wm_total[%]", "Total vs. Wattmeter (total)"),
    ]

    fig, axes = plt.subplots(
        2, len(machines),
        figsize=(9 * len(machines), row_h * 2),
        sharey=False, sharex="col", squeeze=False,
    )

    for row, (err_col, row_label) in enumerate(references):
        for col, machine in enumerate(machines):
            ax = axes[row][col]
            mdf = model_acc[model_acc["machine"] == machine].copy()
            pipelines = [p for p in pipeline_order if p in mdf["pipeline"].astype(str).values]
            mdf["pipeline"] = pd.Categorical(mdf["pipeline"].astype(str), categories=pipelines, ordered=True)
            mdf["model"]    = pd.Categorical(mdf["model"].astype(str), categories=present_models, ordered=True)

            plot_df = mdf.dropna(subset=[err_col])
            sns.boxplot(data=plot_df, x=err_col, y="pipeline", hue="model",
                        palette=MODEL_COLOR, hue_order=present_models, orient="h",
                        dodge=True, width=0.6, fliersize=0, linewidth=1, legend=False, ax=ax)
            sns.stripplot(data=plot_df, x=err_col, y="pipeline", hue="model",
                          palette=MODEL_COLOR, hue_order=present_models, orient="h",
                          dodge=True, jitter=0.12, size=5, alpha=0.7, marker="o",
                          linewidth=0.3, edgecolor="white", legend=False, ax=ax)

            ax.axvline(0, color="0.3", linewidth=1, linestyle="--")
            ax.set_xlabel("Signed error [%]")
            ax.set_ylabel("Pipeline" if col == 0 else "")
            ax.set_title(machine.capitalize() if row == 0 else "")
            if col == len(machines) - 1:
                ax.yaxis.set_label_position("right")
                ax.set_ylabel(row_label, rotation=270, labelpad=14)

    model_handles = [mpatches.Patch(color=MODEL_COLOR[m], label=m) for m in present_models]
    fig.legend(handles=model_handles, title="Model", bbox_to_anchor=(1.01, 0.95),
               loc="upper left", )
    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"model_comparison.png"), dpi=300, bbox_inches="tight")

    return fig


def plot_cpu_vs_rapl_models(
    model_acc: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Signed error of CPU energy estimates vs. total RAPL pkg measurement, one panel
    per machine (side by side). Uses cpu_error_vs_rapl[%] = (CPU_est - RAPL) / RAPL.
    """
    machines = sorted(model_acc["machine"].unique())
    present_models = [m for m in MODEL_ORDER if m in model_acc["model"].astype(str).values]
    n_pipes = max(
        len([p for p in pipeline_order if p in model_acc[model_acc["machine"]==m]["pipeline"].astype(str).values])
        for m in machines
    )
    fig_h = max(4.5, n_pipes * len(present_models) * 0.38 + 1.2)

    fig, axes = plt.subplots(1, len(machines), figsize=(8 * len(machines), fig_h),
                             sharey=False, squeeze=False)
    axes = axes[0]

    for ax, machine in zip(axes, machines):
        mdf = model_acc[model_acc["machine"] == machine].copy()
        mdf["pipeline"] = pd.Categorical(
            mdf["pipeline"].astype(str),
            categories=[p for p in pipeline_order if p in mdf["pipeline"].astype(str).values],
            ordered=True,
        )
        mdf["model"] = pd.Categorical(mdf["model"].astype(str), categories=present_models, ordered=True)
        _error_boxplot(ax, mdf, "cpu_error_vs_rapl[%]", "pipeline", "model",
                       present_models, MODEL_COLOR, "RAPL-pkg-total")
        ax.set_ylabel("Pipeline" if ax is axes[0] else "")
        ax.set_title(machine.capitalize())

    handles = [mpatches.Patch(color=MODEL_COLOR[m], label=m) for m in present_models]
    fig.legend(handles=handles, title="Power model", bbox_to_anchor=(1.01, 0.9), loc="upper left", )
    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"cpu_vs_rapl_models.png"), dpi=300, bbox_inches="tight")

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
        m: base_dir / m / "machine_config.json"
        for m in ["firefly", "ramses"]
    }
    machines = [m for m, p in machine_configs.items() if p.exists()]

    ichnos_nodes_path = Path("assets") / "node_config_ichnos.json"
    ichnos_nodes = json.loads(ichnos_nodes_path.read_text()) if ichnos_nodes_path.exists() else {}

    _ICHNOS_COLOR = {
        "Ichnos (baseline)": "#9B59B6",
        "Ichnos (min-max)":  "#1ABC9C",
        "Ichnos (linear)":   "#2980B9",
    }

    fig, axes = plt.subplots(1, len(machines), figsize=(7 * len(machines), 4.5), sharey=False)
    if len(machines) == 1:
        axes = [axes]

    for ax, machine in zip(axes, machines):
        cfg = json.loads(machine_configs[machine].read_text())
        tdp = cfg["tdp_per_core"]
        threads = cfg["logical_cores"]
        n_cores = np.linspace(0, threads, 300)
        core_frac = n_cores / threads

        # model(1.0) × N_active: per-core watts at full utilisation × active cores
        linear_per_core = _parse_model(cfg["cpu_power_model_linear"])(1.0)
        models = {
            "TDP":                          lambda x, t=tdp, th=threads: t * x * th,
            "Linear fit (nf-co2footprint)": lambda x, pc=linear_per_core, th=threads: pc * x * th,
        }

        ts_runs, ts_avg = _load_ts_points(machine, threads, ts_dir)
        if not ts_runs.empty:
            ax.scatter(ts_runs["n_cores"], ts_runs["total_power"],
                       color="0.5", s=20, alpha=0.4, zorder=2, label="_nolegend_")
            ax.plot(ts_avg["n_cores"], ts_avg["total_power_mean"],
                    color="0.2", linewidth=1.5, linestyle=":", marker="o",
                    markersize=5, zorder=3, label="Turbostress (avg)")

            xs = ts_avg["n_cores"].values.astype(float)
            ys = ts_avg["total_power_mean"].values.astype(float)
            idle_W = float(ys[xs == 0][0]) if 0 in xs else float(ys.min())
            ys_prop = ys - idle_W + idle_W * (xs / threads)
            spline_prop = CubicSpline(xs, ys_prop, extrapolate=True)
            ax.plot(n_cores, np.clip(spline_prop(n_cores), 0, None),
                    color="#54A24B", linewidth=2,
                    label="Turbostress spline (prop. idle)")

        for model_name, fn in models.items():
            ax.plot(n_cores, fn(core_frac), label=model_name,
                    color=MODEL_COLOR[model_name], linewidth=2)

        if machine in ichnos_nodes:
            nc = ichnos_nodes[machine]
            gov = nc["default"]
            coeff, inter = gov["linear"]
            load_pct = core_frac * 100
            ax.plot(n_cores, coeff * load_pct + inter, label="Linear fit (Ichnos)",
                    color=_ICHNOS_COLOR["Ichnos (linear)"], linewidth=2)

        ax.set_xlabel("Active cores")
        ax.set_ylabel("CPU power [W]")
        ax.set_title(machine.capitalize())
        ax.set_xlim(0, threads)
        if ax == axes[0]:
            ax.legend(title="Model / data")

        if parallel_cpus and machine in parallel_cpus:
            for n_inst, mean_cpus in parallel_cpus[machine].items():
                ax.axvline(mean_cpus, color="gray", linestyle="--", linewidth=0.8, alpha=0.6)
                ax.annotate(f"{n_inst}×", xy=(mean_cpus, ax.get_ylim()[1] * 0.95),
                            fontsize=10, fontweight="bold", ha="center", color="0.3")

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"cpu_power_model_curves.png"), dpi=300, bbox_inches="tight")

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
        ax.set_xticklabels(pipelines, rotation=0, ha="center")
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
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"resource_requirements.png"), dpi=300, bbox_inches="tight")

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
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"resource_radar.png"), dpi=300, bbox_inches="tight")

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
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"resource_profile.png"),
                    dpi=300, bbox_inches="tight")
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


def plot_parallelism_timeline(
    raw_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    col: str = "cpus",
    scale: float = 1.0,
    ylabel: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Concurrent resource usage over normalised pipeline time.

    One subplot per pipeline. Mean across replicates as a solid line;
    min–max band across replicates shaded. One line per machine.

    Parameters
    ----------
    col    : column in raw_df to sweep (e.g. "cpus", "memory")
    scale  : divide raw values by this factor before plotting
             (e.g. 1e9 to convert bytes → GB)
    ylabel : y-axis label; defaults to "Concurrent {col}"
    """
    pipelines = [p for p in pipeline_order if p in raw_df["pipeline"].unique()]
    machines  = sorted(raw_df["machine"].unique())
    machine_palette = {m: MACHINE_PALETTE.get(m.capitalize(), "#999999") for m in machines}

    df = raw_df.copy()
    if scale != 1.0:
        df = df.copy()
        df[col] = df[col] / scale

    fig, axes = plt.subplots(1, len(pipelines), figsize=(5 * len(pipelines), 4), sharey=False)
    if len(pipelines) == 1:
        axes = [axes]

    for ax, pipeline in zip(axes, pipelines):
        for machine in machines:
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
            ax.fill_between(norm_t, profiles.min(axis=0), profiles.max(axis=0),
                            color=color, alpha=0.15)
        ax.set_xlabel("Normalised time")
        ax.set_ylabel(ylabel or f"Concurrent {col}")
        ax.set_title(pipeline)
        ax.legend(title="Machine")

    fig.suptitle(f"Concurrent {col} over pipeline runtime (mean ± range across replicates)")
    fig.tight_layout()
    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"parallelism_timeline.png"), dpi=300, bbox_inches="tight")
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
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"concurrent_cpu_power.png"),
                    dpi=300, bbox_inches="tight")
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
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    One figure per machine, one column per pipeline. Each subplot has dual
    y-axes: left = concurrent CPUs, right = estimated CPU power with
    proportional idle attribution (spline adjusted to remove unattributed idle).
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
        cpu_profiles, spline_profiles = [], []
        for _, rep in pdf.groupby("replicate"):
            norm_t, cores = _concurrent_profile(rep, col="cpu_cores_used")
            cpu_profiles.append(cores)
            if spline is not None:
                spline_profiles.append(np.clip(spline(cores), 0, None))
        all_data[pipeline] = (cpu_profiles, spline_profiles)
        global_cpu_max = max(global_cpu_max, max(np.max(p) for p in cpu_profiles))
        if spline_profiles:
            global_pow_max = max(global_pow_max, max(np.max(p) for p in spline_profiles))

    # Pass 2: plot with shared scales
    fig, axes = plt.subplots(1, n_cols, figsize=(5 * n_cols, 5),
                             sharex=True, squeeze=False)

    for col, pipeline in enumerate(pipelines):
        ax_cpu = axes[0][col]
        ax_pow = ax_cpu.twinx()

        if pipeline not in all_data:
            continue
        cpu_profiles, spline_profiles = all_data[pipeline]

        norm_t = np.linspace(0, 1, len(cpu_profiles[0]))
        mean_cpus = np.mean(cpu_profiles, axis=0)

        ax_cpu.plot(norm_t, mean_cpus, color=color, linewidth=2,
                    label="CPUs used / nf-co2footprint estimate [W]")
        ax_cpu.fill_between(norm_t, np.min(cpu_profiles, axis=0),
                            np.max(cpu_profiles, axis=0), color=color, alpha=0.12)

        if spline_profiles:
            ax_pow.plot(norm_t, np.mean(spline_profiles, axis=0), color="#54A24B",
                        linewidth=1.5, linestyle="-", label="Turbostress spline (prop. idle) [W]")

        ax_cpu.set_ylim(0, global_cpu_max * 1.1)
        ax_pow.set_ylim(0, global_cpu_max * 1.1 * tdp)

        ax_cpu.set_axisbelow(True)
        ax_pow.grid(False)

        ax_cpu.set_title(pipeline)
        if col == 0:
            ax_cpu.set_ylabel("Concurrent CPUs")
        else:
            ax_cpu.tick_params(axis="y", left=False, labelleft=False)
        if col == n_cols - 1:
            ax_pow.set_ylabel("Estimated power [W]")
        else:
            ax_pow.tick_params(axis="y", right=False, labelright=False)
        ax_cpu.set_xlabel("Normalised time")

        if col == 0:
            lines_cpu, labels_cpu = ax_cpu.get_legend_handles_labels()
            lines_pow, labels_pow = ax_pow.get_legend_handles_labels()
            ax_cpu.legend(lines_cpu + lines_pow, labels_cpu + labels_pow,
                          loc="upper right", fontsize=10)

    if label is not None:
        axes[0][0].text(-0.12, 1.08, label, transform=axes[0][0].transAxes,
                        fontsize=18, fontweight="bold", va="bottom", ha="left")
    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"cpus_and_power_timeline_{machine}.png"),
                    dpi=300, bbox_inches="tight")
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
            ax.plot(x_grid, mean_density, label=pipeline, color=color, linewidth=1.8)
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
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"task_cpu_distribution.png"),
                    dpi=300, bbox_inches="tight")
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
        "standard":   "#4C78A8",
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

        for ax, profiles in [(ax_cpu, cpu_profiles), (ax_mem, mem_profiles), (ax_rss, rss_profiles)]:
            ax.plot(norm_t, np.mean(profiles, axis=0), color=color, linewidth=2, label=label)
            ax.fill_between(norm_t, np.min(profiles, axis=0),
                            np.max(profiles, axis=0), color=color, alpha=0.12)

    ax_cpu.set_ylabel("Concurrent CPUs\n(%cpu / 100)")
    ax_cpu.legend(title="Concurrent runs")
    ax_mem.set_ylabel("Concurrent allocated\nmemory [GB]")
    ax_rss.set_ylabel("Concurrent peak\nRSS [GB]")
    ax_rss.set_xlabel("Normalised time")
    fig.suptitle(f"{pipeline.capitalize()} on {machine.capitalize()} — concurrent resource usage")
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"parallel_cpu_timeline_{machine}.png"),
                    dpi=300, bbox_inches="tight")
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
    df["RAPL_total[Wh]"]      = df["RAPL_workflow[Wh]"]     + df["RAPL_baseline[Wh]"]
    df["Plugin_total[Wh]"]    = df["Plugin_CPU[Wh]"]         + df["Plugin_memory[Wh]"]
    df["Wattmeter_total[Wh]"] = df["Wattmeter_workflow[Wh]"] + df["Wattmeter_baseline[Wh]"]
    df["err_cpu_rapl[%]"]     = 100 * (df["Plugin_CPU[Wh]"]   - df["RAPL_total[Wh]"])      / df["RAPL_total[Wh]"]
    df["err_total_wm[%]"]     = 100 * (df["Plugin_total[Wh]"] - df["Wattmeter_total[Wh]"]) / df["Wattmeter_total[Wh]"]
    df = df.sort_values("num_parallel")

    series = [
        ("err_cpu_rapl[%]", "Plugin CPU vs. RAPL-pkg-total",           "#E45756", -0.15),
        ("err_total_wm[%]", "Plugin (CPU+mem) vs. Wattmeter total", "#4C78A8",  0.15),
    ]
    x_vals = sorted(df["num_parallel"].unique())
    x_map  = {v: i for i, v in enumerate(x_vals)}

    fig, ax = plt.subplots(figsize=(6, 4.5))
    rng = np.random.default_rng(42)

    for col, label, color, x_offset in series:
        means = []
        for np_val in x_vals:
            sub = df[df["num_parallel"] == np_val][col].dropna()
            xi  = x_map[np_val]
            ax.scatter(xi + rng.uniform(-0.10, 0.10, len(sub)), sub,
                       color=color, edgecolor="white", linewidth=0.4, s=30, alpha=0.7, zorder=3)
            mean, std = sub.mean(), sub.std(ddof=1)
            ax.errorbar(xi + x_offset, mean, yerr=std, fmt=".", color=color,
                        capsize=4, capthick=1.5, markersize=9,
                        markeredgecolor="black", markeredgewidth=0.5, zorder=4)
            means.append(mean)

        ax.plot([x_map[v] + x_offset for v in x_vals], means,
                color=color, linewidth=1.5, label=label, zorder=2)

        # Annotate improvement factor relative to n=1
        base = abs(means[0])
        for np_val, mean in zip(x_vals[1:], means[1:]):
            xi = x_map[np_val]
            factor = base / abs(mean) if abs(mean) > 0.5 else float("inf")
            annotation = f"{factor:.1f}×" if factor < 50 else "≈0"
            dy = -14 if color == "#4C78A8" else 16
            ax.annotate(annotation, xy=(xi + x_offset, mean),
                        xytext=(6, dy), textcoords="offset points",
                        fontsize=8, color=color, fontweight="bold", va="center")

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
        fig.savefig(os.path.join(save_dir, f"parallel_estimation_errors.png"), dpi=300, bbox_inches="tight")
    return fig


def plot_parallel_combined(
    energy_df: pd.DataFrame,
    raw_df: pd.DataFrame,
    machine: str = "ramses",
    pipeline: str = "taxprofiler",
    runs: list[str] = ["standard", "parallel-2", "parallel-3"],
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Side-by-side figure:
      (a) Plugin estimation error vs. concurrent instances
      (b) Concurrent CPU / RSS timeline (2-panel)
    """
    fig = plt.figure(figsize=(14, 4))
    gs = fig.add_gridspec(1, 2, wspace=0.35)
    ax_err = fig.add_subplot(gs[0, 0])
    ax_cpu = fig.add_subplot(gs[0, 1])

    # --- (a) estimation errors ---
    df_e = energy_df[energy_df["run"].isin(runs)].copy()
    df_e["RAPL_total[Wh]"]      = df_e["RAPL_workflow[Wh]"]     + df_e["RAPL_baseline[Wh]"]
    df_e["Plugin_total[Wh]"]    = df_e["Plugin_CPU[Wh]"]         + df_e["Plugin_memory[Wh]"]
    df_e["Wattmeter_total[Wh]"] = df_e["Wattmeter_workflow[Wh]"] + df_e["Wattmeter_baseline[Wh]"]
    df_e["err_cpu_rapl[%]"]     = 100 * (df_e["Plugin_CPU[Wh]"]   - df_e["RAPL_total[Wh]"])      / df_e["RAPL_total[Wh]"]
    df_e["err_total_wm[%]"]     = 100 * (df_e["Plugin_total[Wh]"] - df_e["Wattmeter_total[Wh]"]) / df_e["Wattmeter_total[Wh]"]

    # Proportional idle: scale RAPL baseline by mean concurrent CPU fraction
    df_r_all = raw_df[
        (raw_df["machine"] == machine) &
        (raw_df["pipeline"] == pipeline) &
        (raw_df["run"].isin(runs))
    ].copy()
    df_r_all["cpu_cores"] = df_r_all["%cpu"] / 100
    total_cores = MACHINE_CORES[machine]
    scale_map = {}
    for run in runs:
        rdf = df_r_all[df_r_all["run"] == run]
        if rdf.empty:
            continue
        rep_starts = rdf.groupby("replicate")["start"].min().sort_values()
        groups, cur = [], [rep_starts.index[0]]
        for rep, t in rep_starts.iloc[1:].items():
            if t - rep_starts[cur[-1]] < 5 * 60 * 1000:
                cur.append(rep)
            else:
                groups.append(cur); cur = [rep]
        groups.append(cur)
        batch_means = []
        for group in groups:
            tasks = rdf[rdf["replicate"].isin(group)]
            _, cpus = _concurrent_profile(tasks, col="cpu_cores")
            batch_means.append(cpus.mean())
        scale_map[run] = np.mean(batch_means) / total_cores

    df_e["idle_scale"] = df_e["run"].map(scale_map)
    df_e["RAPL_proportional[Wh]"] = df_e["RAPL_workflow[Wh]"] + df_e["RAPL_baseline[Wh]"] * df_e["idle_scale"]
    df_e["err_cpu_rapl_prop[%]"]  = 100 * (df_e["Plugin_CPU[Wh]"] - df_e["RAPL_proportional[Wh]"]) / df_e["RAPL_proportional[Wh]"]

    df_e = df_e.sort_values("num_parallel")

    series_e = [
        ("err_cpu_rapl_prop[%]", "Plugin CPU vs. RAPL-pkg-prop.",        "#9B59B6", -0.10),
        ("err_total_wm[%]",     "Plugin (CPU+mem) vs. Wattmeter total", "#4C78A8",  0.10),
    ]
    x_vals = sorted(df_e["num_parallel"].unique())
    x_map  = {v: i for i, v in enumerate(x_vals)}
    rng = np.random.default_rng(42)

    for col, label, color, x_offset in series_e:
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
        base = abs(means[0])
        for np_val, mean in zip(x_vals[1:], means[1:]):
            xi = x_map[np_val]
            factor = base / abs(mean) if abs(mean) > 0.5 else float("inf")
            annotation = f"{factor:.1f}×" if factor < 50 else "≈0"
            dy = -14 if color == "#4C78A8" else 16
            ax_err.annotate(annotation, xy=(xi + x_offset, mean),
                            xytext=(6, dy), textcoords="offset points",
                            fontsize=8, color=color, fontweight="bold", va="center")

    ax_err.axhline(0, color="gray", linestyle="--", linewidth=0.8)
    ax_err.set_xticks(range(len(x_vals)))
    ax_err.set_xticklabels([str(v) for v in x_vals])
    ax_err.set_xlabel("Concurrent taxprofiler instances")
    ax_err.set_ylabel("Signed error [%]")
    ax_err.legend(loc="lower right")

    # --- (b) CPU timeline ---
    df_r = raw_df[
        (raw_df["machine"] == machine) &
        (raw_df["pipeline"] == pipeline) &
        (raw_df["run"].isin(runs))
    ].copy()
    df_r["cpu_cores"] = df_r["%cpu"] / 100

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
        "standard":   "#4C78A8",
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
        ax_cpu.fill_between(norm_t, np.min(cpu_profiles, axis=0),
                            np.max(cpu_profiles, axis=0), color=color, alpha=0.12)

        mean_cpus = float(mean_profile.mean())
        ax_cpu.axhline(mean_cpus, color=color, linestyle="--", linewidth=1, alpha=0.6)
        ax_cpu.annotate(f"{mean_cpus:.1f}",
                        xy=(1.01, mean_cpus), xycoords=("axes fraction", "data"),
                        fontsize=9, color=color, fontweight="bold", va="center")

    ax_cpu.set_ylabel("Concurrent CPUs (%cpu / 100)")
    ax_cpu.set_xlabel("Normalised time")
    ax_cpu.legend(title="Concurrent runs")

    # subplot labels
    for ax, lbl in [(ax_err, "(a)"), (ax_cpu, "(b)")]:
        ax.text(-0.02, 1.02, lbl, transform=ax.transAxes,
                fontsize=13, fontweight="bold", va="bottom", ha="left")

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"parallel_combined.png"),
                    dpi=300, bbox_inches="tight")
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
        "Plugin CPU":  ("Plugin_CPU[Wh]",  "#E45756"),
        "RAPL-pkg-total": ("RAPL_total[Wh]", "#4C78A8"),
    }

    x_vals = sorted(df["num_parallel"].unique())
    x_map  = {v: i for i, v in enumerate(x_vals)}

    fig, ax = plt.subplots(figsize=(5, 4.5))
    rng = np.random.default_rng(42)

    for label, (col, color) in series.items():
        means, xs = [], []
        for np_val in x_vals:
            sub = df[df["num_parallel"] == np_val]
            xi  = x_map[np_val]
            jitter = rng.uniform(-0.12, 0.12, len(sub))
            ax.scatter(xi + jitter, sub[col], color=color, edgecolor="white",
                       linewidth=0.4, s=30, alpha=0.7, zorder=3)
            means.append(sub[col].mean())
            xs.append(xi)
        ax.plot(xs, means, color=color, linewidth=2, marker="o",
                markersize=7, markeredgecolor="white", markeredgewidth=0.8,
                label=label, zorder=4)
        # Dashed linear reference: N × single-instance mean
        base = means[0]
        linear = [base * np_val for np_val in x_vals]
        ax.plot(xs, linear, color=color, linewidth=1, linestyle="--", alpha=0.5, zorder=2)
        # Annotate each point with its multiplier relative to single instance
        for xi, mean, np_val in zip(xs[1:], means[1:], x_vals[1:]):
            dy = 20 if np_val == 2 else 0
            ax.annotate(f"{mean/base:.2f}×", xy=(xi, mean),
                        xytext=(8, dy), textcoords="offset points",
                        color=color,  fontweight="bold", va="center")

    ax.set_xticks(range(len(x_vals)))
    ax.set_xticklabels([str(v) for v in x_vals])
    ax.set_xlabel("Concurrent taxprofiler instances")
    ax.set_ylabel("Energy [Wh]")
    if title is not None:
        ax.set_title(title)
    legend_extra = plt.Line2D([0], [0], color="0.5", linewidth=1, linestyle="--", alpha=0.7, label="Expected linear")
    handles, labels = ax.get_legend_handles_labels()
    ax.legend(handles + [legend_extra], labels + ["Expected linear"])
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"parallel_energy_scaling.png"), dpi=300, bbox_inches="tight")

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

    x_vals   = sorted(df["num_parallel"].unique())
    x_map    = {v: i for i, v in enumerate(x_vals)}
    baseline = df[df["num_parallel"] == 1]["Plugin_memory[Wh]"].mean()
    color    = "#B07AA1"

    fig, ax = plt.subplots(figsize=(5, 4.5))
    rng = np.random.default_rng(42)
    means = []

    for np_val in x_vals:
        sub = df[df["num_parallel"] == np_val]
        xi  = x_map[np_val]
        jitter = rng.uniform(-0.12, 0.12, len(sub))
        ax.scatter(xi + jitter, sub["Plugin_memory[Wh]"], color=color,
                   edgecolor="white", linewidth=0.4, s=30, alpha=0.7, zorder=3)
        means.append(sub["Plugin_memory[Wh]"].mean())

    ax.plot(range(len(x_vals)), means, color=color, linewidth=2, marker="o",
            markersize=7, markeredgecolor="white", markeredgewidth=0.8,
            label="Plugin memory", zorder=4)

    # Expected linear scaling reference
    linear_ref = [baseline * v for v in x_vals]
    ax.plot(range(len(x_vals)), linear_ref, color="0.4", linewidth=1.5,
            linestyle="--", label="Expected (linear)", zorder=2)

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
        fig.savefig(os.path.join(save_dir, f"parallel_memory_scaling.png"), dpi=300, bbox_inches="tight")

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

    color = "#4C78A8"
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
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(os.path.join(save_dir, f"parallel_cpu_vs_rapl.png"), dpi=300, bbox_inches="tight")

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
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"percentage_errors.png"),
            dpi=300, bbox_inches="tight",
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
    plot_df = error_df[error_df["reference"].isin(["Wattmeter (workflow)", "Wattmeter (total)"])].copy()
    plot_df["pipeline"] = pd.Categorical(plot_df["pipeline"], categories=pipelines)

    machines = sorted(plot_df["machine"].unique())
    methods  = sorted(plot_df["method"].unique())
    pipelines = [p for p in pipelines if p in plot_df["pipeline"].unique()]

    fig, axes = plt.subplots(
        nrows=len(methods), ncols=len(machines),
        figsize=(5.5 * len(machines), 4.5 * len(methods)),
        sharey="row", squeeze=False,
    )

    for row, method in enumerate(methods):
        for col, machine in enumerate(machines):
            ax = axes[row][col]
            data = plot_df[(plot_df["machine"] == machine) & (plot_df["method"] == method)]
            machine_pipes = [p for p in pipelines if p in data["pipeline"].unique()]

            references_in_data = sorted(data["reference"].unique())
            for reference, pipeline in product(references_in_data, machine_pipes):
                prd = data[(data["pipeline"] == pipeline) & (data["reference"] == reference)]
                if prd.empty:
                    continue

                x_base = np.array([machine_pipes.index(pipeline) for _ in range(len(prd))])
                jitter = np.random.default_rng(42).uniform(-0.18, 0.18, len(x_base))
                color  = REF_PALETTE.get(reference, "#333333")
                errors = prd["signed_error"] * 100
                ax.scatter(x_base + jitter, errors, color=color, edgecolor="black",
                           linewidth=0.3, s=25, alpha=0.55, zorder=3)
                box_ax = ax.boxplot(errors, positions=[x_base[0]], patch_artist=True,
                                    showfliers=False)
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
                ref_patches = [Patch(color=REF_PALETTE[r], label=r) for r in references_in_data]
                ax.legend(handles=ref_patches, title="Reference", loc="upper right", )

    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        fig.savefig(
            os.path.join(save_dir, f"overall_percentage_errors.png"),
            dpi=300, bbox_inches="tight",
        )

    return fig
