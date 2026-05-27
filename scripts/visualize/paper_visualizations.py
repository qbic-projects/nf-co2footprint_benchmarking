import json
import os
import re
from datetime import datetime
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
    "font.size": 12,
    "axes.titlesize": 14,
    "axes.labelsize": 12,
    "axes.titleweight": "bold",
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
    "TDP":           "#F58518",
    "Linear fit":    "#E45756",
    "Static-to-TDP": "#54A24B",
}
MODEL_ORDER = ["TDP", "Linear fit", "Static-to-TDP"]

# Used in percentage-error plots (reference = what you compare against)
REF_PALETTE = {
    "RAPL":      METHOD_COLOR["RAPL"],
    "Wattmeter": METHOD_COLOR["Wattmeter"],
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
    """Draw grouped stacked bars with scatter points for individual observations."""
    n_g = len(bar_groups)
    group_w = 0.72
    bar_w = group_w / n_g
    offsets = np.linspace(-group_w / 2 + bar_w / 2, group_w / 2 - bar_w / 2, n_g)
    x = np.arange(len(x_vals))

    for i, (bot_col, top_col, color, bot_alpha, top_alpha, top_hatch, label) in enumerate(bar_groups):
        for j, xval in enumerate(x_vals):
            pdf = df[df[x_col].astype(str) == str(xval)]
            if bot_col not in pdf.columns or pdf[bot_col].isna().all():
                continue

            xpos = x[j] + offsets[i]
            bot_mean = pdf[bot_col].mean()
            ax.bar(xpos, bot_mean, width=bar_w, facecolor=color, alpha=bot_alpha,
                   edgecolor="white", linewidth=0.4,
                   label=label if j == 0 else "_nolegend_")

            scatter_vals = pdf[bot_col]
            if top_col is not None and top_col in pdf.columns and not pdf[top_col].isna().all():
                top_mean = pdf[top_col].mean()
                ax.bar(xpos, top_mean, width=bar_w, facecolor=color, alpha=top_alpha,
                       hatch=top_hatch, edgecolor="white", linewidth=0.4, bottom=bot_mean,
                       label=f"{label} top" if j == 0 else "_nolegend_")
                scatter_vals = pdf[bot_col] + pdf[top_col]

            ax.scatter([xpos] * len(pdf), scatter_vals.dropna(),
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
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Stacked bar chart of RAPL/Wattmeter (workflow + baseline) and Plugin (CPU + memory)
    per pipeline, one panel per machine.
    """
    machines = sorted(acc["machine"].unique())
    fig, axes = plt.subplots(1, len(machines), figsize=(6 * len(machines), 5.5), sharey=False)
    if len(machines) == 1:
        axes = [axes]

    has_session = (
        "Session_CPU[Wh]" in acc.columns
        and acc["Session_CPU[Wh]"].notna().any()
    )

    bar_groups = [
        ("RAPL_workflow[Wh]",      "RAPL_baseline[Wh]",      METHOD_COLOR["RAPL"],      1.00, 0.30, None,   "RAPL"),
        ("Wattmeter_workflow[Wh]", "Wattmeter_baseline[Wh]", METHOD_COLOR["Wattmeter"], 1.00, 0.30, None,   "Wattmeter"),
        ("Plugin_CPU[Wh]",         "Plugin_memory[Wh]",      PLUGIN_COLOR,              0.85, 0.85, "////", "Plugin workflow"),
    ]
    if has_session:
        bar_groups.append(
            ("Session_CPU[Wh]", "Session_memory[Wh]", SESSION_COLOR, 0.85, 0.85, "////", "Plugin session")
        )

    for ax, machine in zip(axes, machines):
        mdf = acc[acc["machine"] == machine]
        pipelines = [p for p in pipeline_order if p in mdf["pipeline"].astype(str).values]
        x = _draw_stacked_bars(ax, mdf, "pipeline", pipelines, bar_groups)
        ax.set_xticks(x)
        ax.set_xticklabels(pipelines, rotation=15, ha="right")
        ax.set_ylabel("Energy [Wh]")
        ax.set_title(machine.capitalize())

    # Legend inside the last (rightmost) subplot
    _H = lambda lbl: mpatches.Patch(facecolor="none", edgecolor="none", label=lbl)
    def _patch(fc, alpha, lbl, hatch=None):
        return mpatches.Patch(facecolor=fc, alpha=alpha, edgecolor="white",
                              linewidth=0.4, hatch=hatch, label=lbl)
    handles = [
        _H("RAPL"),
        _patch(METHOD_COLOR["RAPL"], 1.00, "  workflow"),
        _patch(METHOD_COLOR["RAPL"], 0.30, "  idle baseline"),
        _H("Wattmeter"),
        _patch(METHOD_COLOR["Wattmeter"], 1.00, "  workflow"),
        _patch(METHOD_COLOR["Wattmeter"], 0.30, "  idle baseline"),
        _H(""),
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
    leg = axes[-1].legend(handles=handles, title="Method / component",
                          loc="upper left", handlelength=1.5, fontsize=8)
    for text in leg.get_texts():
        if text.get_text() in ("RAPL", "Wattmeter", "Plugin workflow", "Plugin session"):
            text.set_fontweight("bold")

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(os.path.join(save_dir, f"energy_components_{ts}.png"), dpi=300, bbox_inches="tight")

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
        ("RAPL_workflow[Wh]",      "RAPL_baseline[Wh]",      METHOD_COLOR["RAPL"],      1.00, 0.30, None,   "RAPL"),
        ("Wattmeter_workflow[Wh]", "Wattmeter_baseline[Wh]", METHOD_COLOR["Wattmeter"], 1.00, 0.30, None,   "Wattmeter"),
        ("Plugin_CPU[Wh]",         "Plugin_memory[Wh]",      PLUGIN_COLOR,              0.85, 0.85, "////", "Plugin workflow"),
    ]
    if has_session:
        bar_groups.append(
            ("Session_CPU[Wh]", "Session_memory[Wh]", SESSION_COLOR, 0.85, 0.85, "////", "Plugin session")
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
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(os.path.join(save_dir, f"parallel_energy_{machine}_{ts}.png"), dpi=300, bbox_inches="tight")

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
    save: bool = False,
    save_dir: str = "out/plots",
) -> list[plt.Figure]:
    """
    Horizontal box+strip plot of signed error vs. RAPL and Wattmeter,
    faceted by machine, one figure per machine.
    """
    panels = [
        ("error_vs_rapl[%]",      "RAPL"),
        ("error_vs_wattmeter[%]", "Wattmeter"),
    ]
    figs = []
    for machine in sorted(model_acc["machine"].unique()):
        mdf = model_acc[model_acc["machine"] == machine].copy()
        mdf["pipeline"] = pd.Categorical(
            mdf["pipeline"].astype(str),
            categories=[p for p in pipeline_order if p in mdf["pipeline"].astype(str).values],
            ordered=True,
        )
        present_models = [m for m in MODEL_ORDER if m in mdf["model"].astype(str).values]
        mdf["model"] = pd.Categorical(mdf["model"].astype(str), categories=present_models, ordered=True)

        n_pipelines = mdf["pipeline"].cat.categories.shape[0]
        fig_h = max(4.5, n_pipelines * len(present_models) * 0.38 + 1.2)
        fig, axes = plt.subplots(1, 2, figsize=(14, fig_h), sharey=True)
        for ax, (error_col, ref_label) in zip(axes, panels):
            _error_boxplot(ax, mdf, error_col, "pipeline", "model",
                           present_models, MODEL_COLOR, ref_label)
            ax.set_ylabel("Pipeline" if ax is axes[0] else "")
        handles = [mpatches.Patch(color=MODEL_COLOR[m], label=m) for m in present_models]
        fig.legend(handles=handles, title="Power model", bbox_to_anchor=(1.01, 0.9), loc="upper left")
        fig.suptitle(f"Power model comparison — {machine.capitalize()}")
        fig.tight_layout()

        if save:
            os.makedirs(save_dir, exist_ok=True)
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            fig.savefig(os.path.join(save_dir, f"model_comparison_{machine}_{ts}.png"), dpi=300, bbox_inches="tight")

        figs.append(fig)
    return figs


def plot_cpu_vs_rapl_models(
    model_acc: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    save: bool = False,
    save_dir: str = "out/plots",
) -> list[plt.Figure]:
    """
    Horizontal box+strip plot comparing CPU energy estimates from each model vs. RAPL.
    One figure per machine.
    """
    figs = []
    for machine in sorted(model_acc["machine"].unique()):
        mdf = model_acc[model_acc["machine"] == machine].copy()

        cpu_long = mdf[["run", "pipeline", "replicate", "model",
                         "Plugin_CPU[Wh]"]].rename(
            columns={"Plugin_CPU[Wh]": "energy[Wh]"}
        )
        rapl_long = (
            mdf[["run", "pipeline", "replicate", "RAPL[Wh]"]]
            .drop_duplicates()
            .rename(columns={"RAPL[Wh]": "energy[Wh]"})
            .assign(model="RAPL")
        )
        long = pd.concat([cpu_long, rapl_long], ignore_index=True)

        hue_order = ["RAPL"] + [m for m in MODEL_ORDER if m in long["model"].astype(str).values]
        palette = {"RAPL": METHOD_COLOR["RAPL"], **MODEL_COLOR}
        long["pipeline"] = pd.Categorical(
            long["pipeline"].astype(str),
            categories=[p for p in pipeline_order if p in long["pipeline"].astype(str).values],
            ordered=True,
        )
        long["model"] = pd.Categorical(long["model"].astype(str), categories=hue_order, ordered=True)

        n_p = long["pipeline"].cat.categories.shape[0]
        fig_h = max(4.5, n_p * len(hue_order) * 0.18 + 1.5)
        fig, ax = plt.subplots(figsize=(10, fig_h))
        sns.boxplot(
            data=long, x="energy[Wh]", y="pipeline", hue="model",
            palette=palette, hue_order=hue_order, orient="h",
            dodge=True, width=0.7, fliersize=0, linewidth=1, legend=False, ax=ax,
        )
        sns.stripplot(
            data=long, x="energy[Wh]", y="pipeline", hue="model",
            palette=palette, hue_order=hue_order, orient="h",
            dodge=True, jitter=0.15, size=5, alpha=0.7,
            linewidth=0.3, edgecolor="white", legend=False, ax=ax,
        )
        ax.set_xlabel("Energy [Wh]")
        ax.set_ylabel("Pipeline")
        handles = [mpatches.Patch(color=palette[h], label=h) for h in hue_order]
        fig.legend(handles=handles, title="Model", bbox_to_anchor=(1.01, 0.9), loc="upper left")
        fig.suptitle(f"CPU energy vs. RAPL — all models ({machine.capitalize()})")
        fig.tight_layout()

        if save:
            os.makedirs(save_dir, exist_ok=True)
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            fig.savefig(os.path.join(save_dir, f"cpu_vs_rapl_models_{machine}_{ts}.png"), dpi=300, bbox_inches="tight")

        figs.append(fig)
    return figs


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
        df = df[df["test"] == "CPUStress"][["load", "PkgWatt"]].copy()
        frames.append(df)
    if not frames:
        return pd.DataFrame(), pd.DataFrame()
    all_runs = pd.concat(frames)
    all_runs["run"] = np.repeat(np.arange(1, len(frames) + 1), len(frames[0]))
    all_runs["power_per_core"] = all_runs["PkgWatt"] / threads
    all_runs["coreUsage_pct"] = all_runs["load"]
    avg = all_runs.groupby("load")["power_per_core"].mean().reset_index()
    avg.columns = ["coreUsage_pct", "power_per_core_mean"]
    return all_runs, avg


def plot_power_model_curves(
    version: str = "4.1",
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Line plots of CPU power model curves (TDP / Linear fit / Static-to-TDP)
    overlaid on turbostress measurements, one panel per machine.
    """
    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    machine_configs = {
        m: base_dir / m / version / "machine_config.json"
        for m in ["firefly", "ramses"]
    }
    machines = [m for m, p in machine_configs.items() if p.exists()]

    fig, axes = plt.subplots(1, len(machines), figsize=(7 * len(machines), 4.5), sharey=False)
    if len(machines) == 1:
        axes = [axes]

    util = np.linspace(0, 1, 300)
    util_pct = util * 100

    for ax, machine in zip(axes, machines):
        cfg = json.loads(machine_configs[machine].read_text())
        tdp = cfg["tdp_per_core"]
        threads = cfg["logical_cores"]

        models = {
            "TDP":           lambda x, t=tdp: t * x,
            "Linear fit":    _parse_model(cfg["cpu_power_model_linear"]),
            "Static-to-TDP": _parse_model(cfg["cpu_power_model_static_tdp"]),
        }

        ts_runs, ts_avg = _load_ts_points(machine, threads, ts_dir)
        if not ts_runs.empty:
            ax.scatter(ts_runs["coreUsage_pct"], ts_runs["power_per_core"],
                       color="0.5", s=20, alpha=0.4, zorder=2, label="_nolegend_")
            ax.plot(ts_avg["coreUsage_pct"], ts_avg["power_per_core_mean"],
                    color="0.2", linewidth=1.5, linestyle=":", marker="o",
                    markersize=5, zorder=3, label="Turbostress (avg)")

        for model_name, fn in models.items():
            ax.plot(util_pct, fn(util), label=model_name,
                    color=MODEL_COLOR[model_name], linewidth=2)

        ax.set_xlabel("CPU utilization [%]")
        ax.set_ylabel("Power per core [W]")
        ax.set_title(machine.capitalize())
        ax.set_xlim(0, 100)
        ax.legend(title="Model / data")

    fig.suptitle("CPU power model curves")
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(os.path.join(save_dir, f"cpu_power_model_curves_{ts}.png"), dpi=300, bbox_inches="tight")

    return fig


# ── Resource requirements plot ────────────────────────────────────────────────

def plot_resource_requirements(
    trace_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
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
        ax.set_xticklabels(pipelines, rotation=15, ha="right")
        if log_scale:
            ax.set_yscale("log")
        if ax is not axes[0]:
            ax.get_legend().remove()
        else:
            ax.legend(title="Machine · type", fontsize=8)

    fig.suptitle("Pipeline resource requirements  (solid = allocated, light = used)")
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(os.path.join(save_dir, f"resource_requirements_{ts}.png"), dpi=300, bbox_inches="tight")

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

        ax.set_title(machine.capitalize(), pad=20, fontweight="bold")
        ax.legend(loc="upper right", bbox_to_anchor=(1.4, 1.15), title="Pipeline")

    fig.suptitle("Resource profile per pipeline (per-axis normalisation)", y=1.02)
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(os.path.join(save_dir, f"resource_radar_{ts}.png"), dpi=300, bbox_inches="tight")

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
        ax.set_xticklabels(machine_pipes, rotation=15, ha="right")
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
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(os.path.join(save_dir, f"resource_profile_{ts}.png"),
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
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Concurrent resource usage over normalised pipeline time (option 1).

    One subplot per pipeline. Mean across replicates as a solid line;
    min–max band across replicates shaded. One line per machine.
    """
    pipelines = [p for p in pipeline_order if p in raw_df["pipeline"].unique()]
    machines  = sorted(raw_df["machine"].unique())
    machine_palette = {m: MACHINE_PALETTE.get(m.capitalize(), "#999999") for m in machines}

    fig, axes = plt.subplots(1, len(pipelines), figsize=(5 * len(pipelines), 4), sharey=False)
    if len(pipelines) == 1:
        axes = [axes]

    for ax, pipeline in zip(axes, pipelines):
        for machine in machines:
            sub = raw_df[(raw_df["pipeline"] == pipeline) & (raw_df["machine"] == machine)]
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
        ax.set_ylabel(f"Concurrent {col}")
        ax.set_title(pipeline)
        ax.legend(title="Machine")

    fig.suptitle(f"Concurrent {col} over pipeline runtime (mean ± range across replicates)")
    fig.tight_layout()
    if save:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(os.path.join(save_dir, f"parallelism_timeline_{ts}.png"), dpi=300, bbox_inches="tight")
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
        x_grid = np.linspace(0, mdf["cores"].max() * 1.05, 500)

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
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(os.path.join(save_dir, f"task_cpu_distribution_{ts}.png"),
                    dpi=300, bbox_inches="tight")
    return fig


# ── Percentage-error plots (existing, kept and updated) ──────────────────────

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
    plot_df = error_df[error_df["reference"].isin(["RAPL", "Wattmeter"])].copy()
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
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(
            os.path.join(save_dir, f"percentage_errors_{ts}.png"),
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
    Percentage-error box/dot plot per pipeline, faceted by estimation method.
    """
    plot_df = error_df[error_df["reference"].isin(["RAPL", "Wattmeter"])].copy()
    plot_df["pipeline"] = pd.Categorical(plot_df["pipeline"], categories=pipelines)

    pipelines_in_plot = plot_df["pipeline"].unique()
    pipelines = [p for p in pipelines if p in pipelines_in_plot]

    methods = plot_df["method"].unique()
    fig, axes = plt.subplots(
        nrows=1, ncols=len(methods),
        figsize=(7 * len(methods), 5),
        sharey=False, squeeze=False,
    )
    axes = axes[0]

    for ax, method in zip(axes, methods):
        data = plot_df[plot_df["method"] == method]

        references_in_data = sorted(data["reference"].unique())
        for reference, pipeline in product(references_in_data, pipelines):
            pipeline_reference_data = data[(data["pipeline"] == pipeline) & (data["reference"] == reference)]
            if pipeline_reference_data.empty:
                continue

            x_base = np.array([list(pipelines).index(pipeline)
                                for pipeline in pipeline_reference_data["pipeline"]])
            jitter = np.random.default_rng(42).uniform(-0.18, 0.18, len(x_base))
            x_pos = x_base + jitter
            color = REF_PALETTE.get(reference, "#333333")
            errors = pipeline_reference_data["signed_error"] * 100
            ax.scatter(
                x_pos, errors,
                color=color, edgecolor="black",
                linewidth=0.3, s=25, alpha=0.55, label=pipeline, zorder=3,
            )

            box_ax = ax.boxplot(errors, positions=[x_base[0]], patch_artist=True, showfliers=False)
            for box, median in zip(box_ax["boxes"], box_ax["medians"]):
                box.set(alpha=0.5, facecolor=color)
                median.set_color("black")

        ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
        ax.set_xlabel("Pipeline")
        ax.set_ylabel("Percentage error [%]")
        ax.set_xticks(range(len(pipelines)))
        ax.set_xticklabels(pipelines, fontfamily="Nimbus Mono PS")

        ref_patches = [Patch(color=REF_PALETTE[r], label=r) for r in references_in_data]
        leg2 = ax.legend(
            handles=ref_patches, title="Reference",
            frameon=True, loc="upper left", bbox_to_anchor=(0, 1),
        )
        ax.add_artist(leg2)

    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(
            os.path.join(save_dir, f"overall_percentage_errors_{ts}.png"),
            dpi=300, bbox_inches="tight",
        )

    return fig
