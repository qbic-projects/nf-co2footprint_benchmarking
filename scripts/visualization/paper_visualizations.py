import json
import os
import re
from pathlib import Path

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.colors import to_rgba
from matplotlib.lines import Line2D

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
_BLUE = "#0072B2"
_SKY_BLUE = "#56B4E9"
_GREEN = "#009E73"
_ORANGE = "#E69F00"

METHOD_COLOR = {
    "RAPL": _BLUE,
    "Wattmeter": _SKY_BLUE,
    "Plugin (post-run TDP)": _GREEN,
    "Plugin session": _ORANGE,
}

IO_COLOR = _SKY_BLUE
PLUGIN_COLOR = METHOD_COLOR["Plugin (post-run TDP)"]

MODEL_COLOR = {
    "TDP": METHOD_COLOR["Plugin (post-run TDP)"],
    "Linear fit (realistic K)": IO_COLOR,
    "Ichnos (baseline)": "#6C329F",  # used for the Ichnos+ bar in plot_idle_attribution_comparison
    "Ichnos (min-max)": "#22C4B5",  # unused: never read for an active plot's color
    "Ichnos (linear)": _BLUE,
}


PIPELINE_MARKERS = {
    "detaxizer": "o",
    "taxprofiler": "D",
    "rnaseq": "X",
    "demo": "*",
}

PIPELINE_ORDER = ["detaxizer", "taxprofiler", "rnaseq"]


def _pipeline_label(name: str) -> str:
    """Display label for a pipeline key, prefixed to make clear these are
    nf-core pipelines (e.g. "detaxizer" -> "nf-core/detaxizer") -- used
    wherever a pipeline name is rendered as visible text (tick labels,
    legend entries, titles), never for data keys/grouping."""
    return f"nf-core/{name}"


def _pipeline_tick_label(name: str) -> str:
    """Two-line version of _pipeline_label for axis tick labels specifically
    (never legend text), so the "nf-core/" prefix doesn't force rotated or
    overlapping ticks: "nf-core/detaxizer" -> "nf-core/\ndetaxizer"."""
    return _pipeline_label(name).replace("nf-core/", "nf-core/\n")

MACHINE_PALETTE = {
    "Ramses": METHOD_COLOR["RAPL"],
    "Firefly": METHOD_COLOR["Plugin (post-run TDP)"],
}

# ── Shared figure constants ───────────────────────────────────────────────────
FIGURE_DPI = 300
PANEL_LABEL_FONTSIZE = 13
PANEL_LABEL_WEIGHT = "bold"


# ── Shared save / panel-label helpers ─────────────────────────────────────────


def _scale_pdf_to_width(path: str, max_width_mm: float) -> None:
    """Uniformly scale a saved PDF's page (text, lines, everything alike) down
    so its width is at most max_width_mm, preserving aspect ratio and the
    original layout exactly. No-op if already within the limit.
    """
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(path)
    page = reader.pages[0]
    width_pt = float(page.mediabox.width)
    max_width_pt = max_width_mm * 72 / 25.4
    if width_pt <= max_width_pt:
        return
    page.scale_by(max_width_pt / width_pt)
    writer = PdfWriter()
    writer.add_page(page)
    with open(path, "wb") as f:
        writer.write(f)


def _save_fig(
    fig: plt.Figure,
    filename: str,
    save_dir: str,
    dpi: int = FIGURE_DPI,
    max_width_mm: float | None = None,
) -> None:
    """Create save_dir if needed and write fig to {save_dir}/{filename}.pdf,
    plus a PNG ({filename}.png, 300 dpi, unscaled) next to it for slides.

    max_width_mm: if given, uniformly scale the saved page down to this width
    (see _scale_pdf_to_width) -- only use on figures already verified to stay
    legible (>=7pt text) at that width, since this scales everything, fonts
    included.
    """
    os.makedirs(save_dir, exist_ok=True)
    path = os.path.join(save_dir, f"{filename}.pdf")
    fig.savefig(path, dpi=dpi, bbox_inches="tight")
    fig.savefig(os.path.join(save_dir, f"{filename}.png"), dpi=300, bbox_inches="tight")
    if max_width_mm is not None:
        _scale_pdf_to_width(path, max_width_mm)


def _zero_line(ax, vertical=False):
    """Zero-error reference line, the same in every error plot: dashed mid
    gray, drawn behind the data (~0.7 pt after _save_fig's scale-down)."""
    line = ax.axvline if vertical else ax.axhline
    line(0, color="0.35", linewidth=1.3, linestyle="--", zorder=1)


def _panel_label(
    ax,
    label: str,
    fontsize: int = PANEL_LABEL_FONTSIZE,
    dx: float = -0.12,
    dy: float = 1.05,
) -> None:
    """Draw a bold "(a)"/"(b)"-style panel label just outside ax's top-left corner."""
    ax.text(
        dx,
        dy,
        label,
        transform=ax.transAxes,
        fontsize=fontsize,
        fontweight=PANEL_LABEL_WEIGHT,
        va="bottom",
        ha="left",
    )


# ── Stacked-bar helpers ───────────────────────────────────────────────────────


def _draw_stacked_bars(ax, df, x_col, x_vals, bar_groups, orientation="vertical"):
    """Draw grouped stacked bars of the mean of each segment column.

    bar_groups: list of dicts with keys:
        label:    str
        color:    str
        segments: list of (col, alpha, hatch) stacked bottom-to-top (or,
                  for orientation="horizontal", left-to-right)

    orientation="horizontal" puts x_vals' categories on the y-axis and stacks
    bars left-to-right instead -- useful when category labels (e.g. long
    "nf-core/<pipeline>" names) don't fit legibly as x-tick labels.
    """
    n_g = len(bar_groups)
    group_w = 0.72
    bar_w = group_w / n_g
    offsets = np.linspace(-group_w / 2 + bar_w / 2, group_w / 2 - bar_w / 2, n_g)
    x = np.arange(len(x_vals))
    bar_fn = ax.bar if orientation == "vertical" else ax.barh
    size_kwarg = "width" if orientation == "vertical" else "height"
    stack_kwarg = "bottom" if orientation == "vertical" else "left"

    for i, group in enumerate(bar_groups):
        label = group["label"]
        color = group["color"]
        segments = group["segments"]

        for j, xval in enumerate(x_vals):
            pdf = df[df[x_col].astype(str) == str(xval)]
            xpos = x[j] + offsets[i]

            running_stack = 0.0
            first = True

            for col, alpha, hatch in segments:
                if col not in pdf.columns or pdf[col].isna().all():
                    continue
                seg_mean = pdf[col].mean()
                bar_fn(
                    xpos,
                    seg_mean,
                    facecolor=color,
                    alpha=alpha,
                    hatch=hatch,
                    label=label if (j == 0 and first) else "_nolegend_",
                    **{size_kwarg: bar_w, stack_kwarg: running_stack},
                )
                running_stack += seg_mean
                first = False
    return x


# ── Energy component plots ────────────────────────────────────────────────────


MACHINE_CORES = {
    "ramses": 64,
    "firefly": 12,
}

MACHINE_MEMORY_GB = {
    "ramses": 128,
    "firefly": 128,
}


def _scale_energy_components_proportional(
    acc: pd.DataFrame, trace_df: pd.DataFrame
) -> pd.DataFrame:
    """
    Scale CPU idle by mean(cpus_concurrent) / total_logical_cores and memory
    idle by mean(memory_concurrent) / total_memory, per (machine, pipeline).
    Drops Session_* columns (proportional attribution isn't defined for the
    session-level view). Used by panel (a) of plot_estimation_accuracy_overview.
    """
    cpu_baseline_cols = [
        "RAPL_baseline[Wh]",
        "Wattmeter_baseline[Wh]",
    ]
    mem_baseline_cols = [
        "RAPL_memory_baseline[Wh]",
    ]

    fracs = (
        trace_df.groupby(["machine", "pipeline"], observed=True)
        .agg(
            cpu_concurrent=("cpus_concurrent", "mean"),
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
    return scaled.drop(columns=session_cols)


def _compute_single_run_model_data(
    machine: str,
    pipeline: str,
    model_acc: pd.DataFrame,
    runs: list[str],
    version: str,
    base_dir: Path,
    ts_dir: Path,
    fit_method: str,
) -> dict:
    """
    RAPL/TDP/linear-fit/Ichnos+ CPU energy for one (machine, pipeline),
    averaged across the given runs' replicates. Same turbostress power-curve
    fit and idle-attribution conventions as the paper's idle-attribution figure,
    for a single (machine, pipeline).
    """
    ichnos_model_name = {"linear": "Ichnos (linear)", "minmax": "Ichnos (min-max)"}[
        fit_method
    ]

    threads = MACHINE_CORES[machine]
    _, ts_avg = _load_ts_points(machine, threads, ts_dir)
    xs = ts_avg["n_cores"].values.astype(float)
    ys = ts_avg["total_power_mean"].values.astype(float)
    if fit_method == "minmax":
        min_watts = float(ys[xs == 0][0]) if 0 in xs else float(ys.min())
        max_watts = float(ys[xs == threads][0]) if threads in xs else float(ys.max())
        a_per_core = (max_watts - min_watts) / threads
    else:
        a_raw, _ = np.polyfit(xs / threads, ys, 1)
        a_per_core = a_raw / threads

    trace_frames, rapl_frames = [], []
    for run_name in runs:
        pt = (
            base_dir
            / machine
            / version
            / run_name
            / "summaries"
            / "summary_execution_trace_runs.tsv"
        )
        pr = (
            base_dir
            / machine
            / version
            / run_name
            / "summaries"
            / "summary_rapl_runs.tsv"
        )
        if pt.exists():
            trace_frames.append(pd.read_csv(pt, sep="\t"))
        if pr.exists():
            rapl_frames.append(pd.read_csv(pr, sep="\t"))
    trace = pd.concat(trace_frames, ignore_index=True)
    trace = trace[trace["pipeline"] == pipeline]
    rapl = pd.concat(rapl_frames, ignore_index=True)
    rapl = rapl[rapl["pipeline"] == pipeline]

    cpu_usage_time = trace["cpu_usage_time[CPUh]"].mean()
    cpus_concurrent = trace["cpus_concurrent"].mean()

    rapl_workflow = rapl["energy_consumption[Wh]"].mean()
    rapl_total = rapl["total_energy_consumption[Wh]"].mean()
    rapl_idle_full = rapl_total - rapl_workflow
    rapl_idle_alloc = rapl_idle_full * (cpus_concurrent / threads)

    linear_dynamic_Wh = a_per_core * cpu_usage_time

    macc = model_acc.copy()
    macc["pipeline"] = macc["pipeline"].astype(str)
    macc["machine"] = macc["machine"].astype(str)

    tdp_total_Wh = macc[
        (macc["model"] == "TDP")
        & (macc["pipeline"] == pipeline)
        & (macc["machine"] == machine)
    ]["Plugin_CPU[Wh]"].mean()

    # nf-co2footprint's own reported linear-fit total for this (machine,
    # pipeline); its idle term is back-derived as the residual against our
    # shared dynamic term, matching the same convention used for Ichnos+
    # below -- by construction, dynamic_Wh + idle_alloc_Wh reproduces
    # linear_actual_Wh exactly, so this bar's total matches the plugin's
    # actual accuracy-table figure rather than a from-scratch reconstruction.
    linear_actual_Wh = macc[
        (macc["model"] == "Linear fit")
        & (macc["pipeline"] == pipeline)
        & (macc["machine"] == machine)
    ]["Plugin_CPU[Wh]"].mean()
    linear_idle_alloc_Wh = linear_actual_Wh - linear_dynamic_Wh

    # Ichnos+'s own reported total for this (machine, pipeline); its idle
    # term is back-derived as the residual against our shared dynamic term,
    # since Ichnos+ doesn't expose dynamic/idle separately -- by
    # construction, dynamic_Wh + idle_full_Wh reproduces ichnos_actual_Wh
    # exactly.
    ichnos_actual_Wh = macc[
        (macc["model"] == ichnos_model_name)
        & (macc["pipeline"] == pipeline)
        & (macc["machine"] == machine)
    ]["Plugin_CPU[Wh]"].mean()
    linear_idle_full_Wh = ichnos_actual_Wh - linear_dynamic_Wh

    return {
        "rapl_workflow": rapl_workflow,
        "rapl_idle_full": rapl_idle_full,
        "rapl_idle_alloc": rapl_idle_alloc,
        "tdp_total_Wh": tdp_total_Wh,
        "linear_dynamic_Wh": linear_dynamic_Wh,
        "linear_idle_alloc_Wh": linear_idle_alloc_Wh,
        "linear_idle_full_Wh": linear_idle_full_Wh,
    }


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


# stress-ng memory calibration per machine (Ichnos's measure-memory.sh,
# RAPL dram domain), relative to the turbostress directory.
MEMORY_CALIBRATION_FILES = {
    "firefly": Path("2026-12-07") / "memory.csv",
}


def plot_dram_power_curve(
    machine: str = "firefly",
    ts_dir: Path | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    RAPL DRAM power vs. stressed memory from the stress-ng memory
    calibration (Ichnos's measure-memory.sh: one `stress-ng --vm` worker
    holding 0-100% of the usable memory, 30 s per step, one run). The
    0 GB point is idle. Half-width figure (85 mm) in the style of the other
    paper figures.
    """
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"
    df = pd.read_csv(ts_dir / MEMORY_CALIBRATION_FILES[machine])

    # Half-width figure in the style of the other paper figures: 6.5-inch
    # canvas scaled to GigaScience's 85 mm column width, 16-19 pt fonts,
    # calibration measurements in gray as in plot_cpu_power_fits.
    fig, ax = plt.subplots(figsize=(6.5, 5.6))
    ax.plot(
        df["ram"], df["watts"], color="0.3", linewidth=1.6,
        marker="o", markersize=7, markeredgecolor="white", markeredgewidth=0.8,
    )
    ax.set_xlim(left=-0.03 * df["ram"].max(), right=1.03 * df["ram"].max())
    ax.set_ylim(bottom=0)
    ax.set_xlabel("Stressed memory [GB]", fontsize=18)
    ax.set_ylabel("DRAM power [W]", fontsize=18)
    ax.tick_params(axis="both", labelsize=17)
    ax.set_title(machine.capitalize(), fontsize=19)
    fig.tight_layout()

    if save:
        _save_fig(fig, f"{machine}_dram_power_curve", save_dir, max_width_mm=85)

    return fig


def _draw_reservation_power_panel(ax, machine, base_dir, ts_dir):
    """CPU power attributed to a workflow vs. CPU utilization u for the two
    extreme reservations (the mechanic of plot_cpu_power_requested_cores),
    from the turbostress curve P and the machine config. Solid = whole machine reserved (upper bound), dashed = reserved
    = used cores (lower bound; real tasks reserve more than they use); every
    real run lies between, depending on its reserved share s. The linear
    fit's range is shaded.

    Measured (RAPL-cpu-prop): (P(u) - P(0)) + P(0) x s, i.e. the raw curve
    for s = 1 and the proportional-idle spline for s = u. Plugin linear fit
    (per-core slope a, intercept b): a x cores x u + b x cores x s, i.e.
    Ichnos+'s line for s = 1 and a line through the origin for s = u."""
    from scipy.interpolate import CubicSpline

    cfg = json.loads((base_dir / machine / "machine_config.json").read_text())
    threads = cfg["logical_cores"]
    linear_fn = _parse_model(cfg["cpu_power_model_linear"])
    b, a = linear_fn(0.0), linear_fn(1.0) - linear_fn(0.0)
    u = np.linspace(0, 1, 301)

    _, ts_avg = _load_ts_points(machine, threads, ts_dir)
    xs = ts_avg["n_cores"].values.astype(float) / threads
    ys = ts_avg["total_power_mean"].values.astype(float)
    idle_w = float(ys[xs == 0][0]) if 0 in xs else float(ys.min())
    measured_used = np.clip(
        CubicSpline(xs, ys - idle_w + idle_w * xs, extrapolate=True)(u), 0, None
    )
    linear_full = threads * (a * u + b)
    linear_used = threads * (a + b) * u

    gray = "0.3"
    ax.fill_between(100 * u, linear_used, linear_full, color=_ORANGE, alpha=0.15,
                    linewidth=0, zorder=1)
    measured_full = np.clip(CubicSpline(xs, ys, extrapolate=True)(u), 0, None)
    ax.plot(100 * u, measured_full, color=gray, linewidth=1.6, zorder=3)
    ax.plot(100 * u, measured_used, color=gray, linewidth=1.6, linestyle="--", zorder=3)
    ax.plot(100 * u, linear_full, color=_ORANGE, linewidth=1.8, zorder=3)
    ax.plot(100 * u, linear_used, color=_ORANGE, linewidth=1.8, linestyle="--", zorder=3)

    ax.set_xlim(0, 100)
    ax.set_ylim(0, None)
    ax.set_xlabel("CPU utilization [%]", fontsize=18)
    ax.set_ylabel("CPU power attributed [W]", fontsize=18)
    ax.tick_params(axis="both", labelsize=17)
    ax.set_title(machine.capitalize(), fontsize=19)


def plot_cpu_power_fits(
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    How the plugin's CPU power models relate to the turbostress readings, per
    machine ((a) Firefly, (b) Ramses): CPU power of the whole machine vs. CPU
    utilization for the individual readings (3 iterations per load level),
    the machine-specific linear fit (Ichnos+'s approach) and the default TDP
    model. No reservation of cores is involved here; that mechanic is
    explained by plot_cpu_power_requested_cores.
    """
    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    gray = "0.3"
    u = np.linspace(0, 1, 301)
    fig, (ax_a, ax_b) = plt.subplots(1, 2, figsize=(13, 5.6))
    fig.subplots_adjust(left=0.08, right=0.98, bottom=0.30, top=0.91, wspace=0.3)
    for ax, machine, label in [(ax_a, "firefly", "(a)"), (ax_b, "ramses", "(b)")]:
        cfg = json.loads((base_dir / machine / "machine_config.json").read_text())
        threads = cfg["logical_cores"]
        linear_fn = _parse_model(cfg["cpu_power_model_linear"])
        b, a = linear_fn(0.0), linear_fn(1.0) - linear_fn(0.0)
        readings, _ = _load_ts_points(machine, threads, ts_dir)

        ax.scatter(readings["load"], readings["PkgWatt"], s=50, color=gray,
                   edgecolors="none", alpha=0.55, zorder=4)
        ax.plot(100 * u, threads * (a * u + b), color=_ORANGE, linewidth=1.8, zorder=3)
        ax.plot(100 * u, cfg["tdp_per_core"] * threads * u, color=MODEL_COLOR["TDP"],
                linewidth=1.8, zorder=3)
        ax.set_xlim(0, 100)
        ax.set_ylim(0, None)
        ax.set_xlabel("CPU utilization [%]", fontsize=18)
        ax.set_ylabel("CPU power [W]", fontsize=18)
        ax.tick_params(axis="both", labelsize=17)
        ax.set_title(machine.capitalize(), fontsize=19)
        _panel_label(ax, label, fontsize=19, dy=1.05)

    header = "CPU power"
    handles = [
        _legend_header(header),
        Line2D([0], [0], color=gray, linestyle="none", marker="o", markersize=8,
               alpha=0.55, label="  measured (turbostress)"),
        Line2D([0], [0], color=_ORANGE, linewidth=1.8, label="  linear fit (calibrated)"),
        Line2D([0], [0], color=MODEL_COLOR["TDP"], linewidth=1.8, label="  TDP (default)"),
    ]
    leg = fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.19),
                     handlelength=1.8, fontsize=16, frameon=False)
    _bold_headers(leg, {header})

    if save:
        _save_fig(fig, "cpu_power_fits", save_dir, max_width_mm=170)
    return fig


def plot_cpu_power_fit_single(
    machine: str = "firefly",
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    One-machine version of plot_cpu_power_fits for presentation slides:
    measured CPU power, the calibrated linear fit and the default TDP model,
    with generic labels and no title, legend inside the axes. Saved as cpu_power_fit_<machine>.pdf/.png.
    """
    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    cfg = json.loads((base_dir / machine / "machine_config.json").read_text())
    threads = cfg["logical_cores"]
    linear_fn = _parse_model(cfg["cpu_power_model_linear"])
    b, a = linear_fn(0.0), linear_fn(1.0) - linear_fn(0.0)
    readings, _ = _load_ts_points(machine, threads, ts_dir)
    u = np.linspace(0, 1, 301)

    fig, ax = plt.subplots(figsize=(8, 5.6))
    ax.scatter(readings["load"], readings["PkgWatt"], s=60, color="0.3",
               edgecolors="none", alpha=0.55, zorder=4,
               label="measured")
    ax.plot(100 * u, threads * (a * u + b), color=_ORANGE, linewidth=2.4, zorder=3,
            label="calibrated model (fit to measurements)")
    ax.plot(100 * u, cfg["tdp_per_core"] * threads * u, color=MODEL_COLOR["TDP"],
            linewidth=2.4, zorder=3, label="default model (based on TDP)")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, None)
    ax.set_xlabel("CPU utilization [%]", fontsize=18)
    ax.set_ylabel("CPU power [W]", fontsize=18)
    ax.tick_params(axis="both", labelsize=17)
    ax.legend(loc="upper left", fontsize=16, frameon=False, handlelength=1.8)
    fig.tight_layout()

    if save:
        _save_fig(fig, f"cpu_power_fit_{machine}", save_dir)
    return fig


def plot_cpu_power_requested_cores(
    run_power: pd.DataFrame | None = None,
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    How requested vs. used cores enter the machine-specific functions, per
    machine ((a) Firefly, (b) Ramses): CPU power attributed to a workflow vs.
    CPU utilization for the measurement (turbostress, RAPL-cpu-prop
    convention) and the linear fit, each for the two extreme reservations:
    the whole machine reserved (solid; upper bound, Ichnos+'s assumption)
    and reserved = used cores (dashed; lower bound). Real runs lie between
    (shaded), depending on their reserved share (see
    _draw_reservation_power_panel). The TDP model does not depend on it and
    is shown in plot_cpu_power_fits.

    Optional `run_power` (paper_tables.load_run_power, one or more machines)
    adds real runs to their machine's panel at their CPU utilization: measured RAPL-cpu-prop
    (gray dot) and the linear-fit estimate (orange dot) as average power
    over the run, joined by a thin line and labelled with the pipeline.

    Colors follow the other paper figures: the linear fit in orange,
    measurements in gray.
    """
    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    fig, (ax_a, ax_b) = plt.subplots(1, 2, figsize=(13, 6.2))
    # Not tight_layout(): it doesn't know about the figure-level legend hung
    # below the axes. Explicit margins instead, reserving space for it.
    fig.subplots_adjust(left=0.08, right=0.98, bottom=0.31, top=0.91, wspace=0.3)
    for ax, machine, label in [(ax_a, "firefly", "(a)"), (ax_b, "ramses", "(b)")]:
        _draw_reservation_power_panel(ax, machine, base_dir, ts_dir)
        _panel_label(ax, label, fontsize=19, dy=1.05)
        if run_power is None:
            continue
        machine_runs = run_power[run_power["machine"] == machine]
        for _, r in machine_runs.iterrows():
            x = r["utilization_pct"]
            ax.plot([x, x], [r["linear_w"], r["measured_w"]], color="0.5",
                    linewidth=1.0, zorder=4)
            ax.scatter([x], [r["measured_w"]], s=70, color="0.3",
                       edgecolors="white", linewidths=0.8, zorder=5)
            ax.scatter([x], [r["linear_w"]], s=70, color=_ORANGE,
                       edgecolors="white", linewidths=0.8, zorder=5)
        # Labels stacked, right-aligned, in the empty lower-right area (below
        # the model lines), ordered like the runs' estimates so the leader
        # lines to the estimate dots don't cross; keeps runs at similar
        # utilization (e.g. 10% and 12%) unambiguous.
        y_max = ax.get_ylim()[1]
        ordered = machine_runs.sort_values("linear_w", ascending=False)
        for i, (_, r) in enumerate(ordered.iterrows()):
            ax.annotate(
                _pipeline_label(r["pipeline"]),
                xy=(r["utilization_pct"], r["linear_w"]),
                xytext=(97, (0.25 - 0.09 * i) * y_max), textcoords="data",
                ha="right", va="center", fontsize=14, color="0.25",
                arrowprops=dict(arrowstyle="-", color="0.45", linewidth=0.9,
                                shrinkA=2, shrinkB=5),
                zorder=6,
            )

    # Three side-by-side legend blocks (at most four rows) below the panels.
    gray = "0.3"
    blocks = [
        (
            "Requested cores",
            [
                Line2D([0], [0], color=gray, linewidth=1.6, label="  whole machine"),
                Line2D([0], [0], color=gray, linewidth=1.6, linestyle="--",
                       label="  = used cores"),
            ],
        ),
        (
            "CPU power",
            [
                Line2D([0], [0], color=gray, linewidth=1.6,
                       label="  measured (turbostress)"),
                Line2D([0], [0], color=_ORANGE, linewidth=1.8,
                       label="  linear fit (calibrated)"),
            ],
        ),
    ]
    if run_power is not None:
        blocks.append(
            (
                "Single runs",
                [
                    Line2D([0], [0], color="0.3", linestyle="none", marker="o",
                           markersize=8, markeredgecolor="white",
                           label="  measured (RAPL)"),
                    Line2D([0], [0], color=_ORANGE, linestyle="none", marker="o",
                           markersize=8, markeredgecolor="white",
                           label="  linear fit"),
                ],
            )
        )
    x_positions = [0.07, 0.33, 0.70] if run_power is not None else [0.14, 0.5]
    for (header, handles), x in zip(blocks, x_positions):
        leg = fig.legend(
            handles=[_legend_header(header), *handles], loc="upper left",
            bbox_to_anchor=(x, 0.19), handlelength=1.8, fontsize=16, frameon=False,
        )
        _bold_headers(leg, {header})

    if save:
        _save_fig(fig, "cpu_power_requested_cores", save_dir, max_width_mm=170)
    return fig


# ── CPU usage vs. estimation error (all runs) ─────────────────────────────────


def load_cpu_usage_vs_error_data(
    specs: list[tuple[str, str, str, str]],
    base_dir: Path | None = None,
    linear_filename: str | None = "summary_plugin_post_run_linear_fit_runs.tsv",
) -> pd.DataFrame:
    """
    Per-replicate TDP CPU-energy error vs. RAPL-cpu-prop, paired with that
    replicate's measured concurrent CPU usage -- across an arbitrary set of
    (machine, version, run) triples, each read with its own plugin summary
    filename (most runs use "summary_plugin_post_run_runs.tsv"; Firefly 4.3
    reports its default-model CPU energy directly in
    "summary_plugin_runs.tsv" since its live session already separates
    head-job energy, so no post-run recomputation step was needed for it).

    `specs`: list of (machine, version, run, plugin_filename).

    The returned "model" column is "TDP" for rows read from each spec's
    plugin_filename (the default TDP model). If `linear_filename` is given,
    the same error is additionally computed from that file -- the plugin's
    post-run recomputation with the linear-fit CPU power model -- and
    returned as "Linear fit" rows; specs whose run has no such file simply
    contribute no "Linear fit" rows.

    RAPL's idle baseline is scaled by mean *allocated* concurrent cores
    (cpus_concurrent / MACHINE_CORES[machine]) -- the same convention as
    rapl_prop[Wh] everywhere else in this codebase -- while the returned
    "cpu_usage"/"cpu_utilization_pct" columns use each replicate's own
    *measured* cpu_usage_concurrent[CPUs], the latter normalized by that
    machine's logical core count so Ramses (64) and Firefly (12) are
    comparable on the same 0-100% scale.
    """
    if base_dir is None:
        base_dir = Path("out") / "measurements"

    rows = []
    for machine, version, run, plugin_filename in specs:
        run_dir = base_dir / machine / version / run / "summaries"
        rapl_p = run_dir / "summary_rapl_runs.tsv"
        plugin_p = run_dir / plugin_filename
        trace_p = run_dir / "summary_execution_trace_runs.tsv"
        if not (rapl_p.exists() and plugin_p.exists() and trace_p.exists()):
            continue
        model_paths = [("TDP", plugin_p)]
        if linear_filename is not None and (run_dir / linear_filename).exists():
            model_paths.append(("Linear fit", run_dir / linear_filename))

        def _add_replicate(d):
            d = d.copy()
            d["timestamp"] = pd.to_datetime(d["timestamp"])
            d = d.sort_values(["pipeline", "timestamp"]).reset_index(drop=True)
            d["replicate"] = d.groupby("pipeline").cumcount() + 1
            return d

        rapl = _add_replicate(pd.read_csv(rapl_p, sep="\t"))
        trace = _add_replicate(pd.read_csv(trace_p, sep="\t"))
        trace = trace[trace["pipeline"] != "demo"]

        threads = MACHINE_CORES[machine]
        alloc_scale = (
            trace.groupby("pipeline")["cpus_concurrent"].mean() / threads
        )

        for model, model_p in model_paths:
            plugin = _add_replicate(pd.read_csv(model_p, sep="\t"))
            for pipeline in sorted(set(rapl["pipeline"]) & set(plugin["pipeline"])):
                if pipeline == "demo" or pipeline not in alloc_scale.index:
                    continue
                r = rapl[rapl["pipeline"] == pipeline]
                p = plugin[plugin["pipeline"] == pipeline]
                t = trace[trace["pipeline"] == pipeline]
                m = r.merge(p, on="replicate", suffixes=("_rapl", "_plugin"))
                m = m.merge(
                    t[["replicate", "cpu_usage_concurrent[CPUs]"]], on="replicate"
                )
                rapl_idle = m["total_energy_consumption[Wh]_rapl"] - m["energy_consumption[Wh]_rapl"]
                rapl_prop = m["energy_consumption[Wh]_rapl"] + rapl_idle * alloc_scale[pipeline]
                err_pct = 100 * (m["energy_consumption CPU[Wh]"] - rapl_prop) / rapl_prop

                rows.append(
                    pd.DataFrame(
                        {
                            "model": model,
                            "machine": machine,
                            "version": version,
                            "run": run,
                            "pipeline": pipeline,
                            "cpu_usage": m["cpu_usage_concurrent[CPUs]"],
                            "cpu_utilization_pct": 100
                            * m["cpu_usage_concurrent[CPUs]"]
                            / threads,
                            "err_pct": err_pct,
                        }
                    )
                )

    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


# ── Shared drawing helpers for the accuracy figures ───────────────────────────


def _legend_header(label):
    """Invisible legend entry used as a bold group header."""
    return mpatches.Patch(facecolor="none", edgecolor="none", label=label)


def _bold_headers(legend, headers):
    for text in legend.get_texts():
        if text.get_text() in headers:
            text.set_fontweight("bold")
            text.set_fontsize(17)


def _legend_marker(**kwargs):
    kwargs.setdefault("markersize", 11)
    return Line2D([0], [0], linestyle="none", **kwargs)


def _draw_energy_components_panel(ax, acc, trace_df, machine, pipeline_order):
    """Proportional-idle energy components (RAPL / Wattmeter /
    nf-co2footprint, CPU + memory) of one machine as grouped stacked bars.
    Returns the legend handles (two columns of header + items groups) and
    the header labels to embolden."""
    ALPHA_SCALE = 0.95
    a = lambda x: x * ALPHA_SCALE  # noqa: E731

    def _patch(fc, alpha, lbl, hatch=None):
        return mpatches.Patch(facecolor=fc, alpha=alpha, hatch=hatch, label=lbl)

    scaled = _scale_energy_components_proportional(acc, trace_df)
    mdf = scaled[scaled["machine"] == machine]
    pipes = [p for p in pipeline_order if p in mdf["pipeline"].astype(str).values]

    has_rapl_mem = (
        "RAPL_memory_workflow[Wh]" in mdf.columns
        and mdf["RAPL_memory_workflow[Wh]"].notna().any()
    )
    rapl_segments = [
        ("RAPL_workflow[Wh]", a(1.00), None),
        ("RAPL_baseline[Wh]", a(0.30), None),
    ]
    if has_rapl_mem:
        rapl_segments += [
            ("RAPL_memory_workflow[Wh]", a(1.00), "////"),
            ("RAPL_memory_baseline[Wh]", a(0.30), "////"),
        ]
    bar_groups = [
        {"label": "RAPL", "color": METHOD_COLOR["RAPL"], "segments": rapl_segments},
        {
            "label": "Wattmeter",
            "color": METHOD_COLOR["Wattmeter"],
            "segments": [
                ("Wattmeter_workflow[Wh]", a(1.00), None),
                ("Wattmeter_baseline[Wh]", a(0.30), None),
            ],
        },
        {
            "label": "nf-co2footprint",
            "color": PLUGIN_COLOR,
            "segments": [
                ("Plugin_CPU[Wh]", a(0.85), None),
                ("Plugin_memory[Wh]", a(0.85), "////"),
            ],
        },
    ]
    x = _draw_stacked_bars(ax, mdf, "pipeline", pipes, bar_groups)
    ax.set_xticks(x)
    ax.set_xticklabels([_pipeline_tick_label(p) for p in pipes], fontsize=17)
    ax.set_ylabel("Energy [Wh]", fontsize=18)
    ax.tick_params(axis="y", labelsize=17)

    # Dense grid, no blank filler cells: split RAPL into "cpu"/"mem" columns
    # when both exist so every column has exactly one header + two items
    # (active on top, idle/memory below).
    rapl = METHOD_COLOR["RAPL"]
    if has_rapl_mem:
        columns = [
            (
                "RAPL cpu",
                [
                    _patch(rapl, a(1.00), "  workflow"),
                    _patch(rapl, a(0.30), "  idle (prop)"),
                ],
            ),
            (
                "RAPL mem",
                [
                    _patch(rapl, a(1.00), "  workflow", hatch="////"),
                    _patch(rapl, a(0.30), "  idle (prop)", hatch="////"),
                ],
            ),
        ]
    else:
        columns = [
            (
                "RAPL",
                [
                    _patch(rapl, a(1.00), "  workflow"),
                    _patch(rapl, a(0.30), "  idle baseline"),
                ],
            ),
        ]
    columns += [
        (
            "Wattmeter",
            [
                _patch(METHOD_COLOR["Wattmeter"], a(1.00), "  workflow"),
                _patch(METHOD_COLOR["Wattmeter"], a(0.30), "  idle (prop)"),
            ],
        ),
        (
            "nf-co2footprint",
            [
                _patch(PLUGIN_COLOR, a(0.85), "  CPU"),
                _patch(PLUGIN_COLOR, a(0.85), "  memory", hatch="////"),
            ],
        ),
    ]
    # Two legend columns, each stacking two header+items groups (RAPL cpu/ram
    # in column 1, Wattmeter/nf-co2footprint in column 2).
    handles = [
        h
        for label, items in columns[:2] + columns[2:]
        for h in [_legend_header(label), *items]
    ]
    return handles, {label for label, _ in columns}


def _draw_trend_line(
    ax, x, y, label, linestyle="-", color="0.3", linewidth=1.5,
    label_color="0.25", label_va="bottom",
):
    """Least-squares line through (x, y), extended 3 units past the data,
    labelled directly (rotated along the line) in the middle of the widest
    gap between x values so the label doesn't sit on top of a marker."""
    slope, intercept = np.polyfit(x, y, 1)
    trend_x = np.array([np.min(x) - 3, np.max(x) + 3])
    ax.plot(
        trend_x, intercept + slope * trend_x,
        color=color, linewidth=linewidth, linestyle=linestyle, zorder=0.5,
    )
    xs = np.sort(np.asarray(x))
    gap = int(np.argmax(np.diff(xs)))
    label_x = xs[gap : gap + 2].mean()
    ax.text(
        label_x, intercept + slope * label_x, label,
        rotation=np.degrees(np.arctan(slope)), rotation_mode="anchor",
        transform_rotates_text=True, ha="center", va=label_va,
        fontsize=15, color=label_color, style="italic",
    )


def _run_means(data, x_col):
    """Mean x and error per (machine, version, run, pipeline, model)."""
    return (
        data.groupby(["machine", "version", "run", "pipeline", "model"])
        .agg(x=(x_col, "mean"), y=("err_pct", "mean"))
        .reset_index()
    )


def _draw_paired_errors(
    ax,
    means,
    default,
    calibrated,
    trends=True,
    emphasize_default=False,
    label_parallel=True,
    mark_memory_optimized=False,
):
    """One vertical pair per run (`means` from _run_means), joined by a line
    in the machine's color; marker = pipeline. With `label_parallel`, "N×"
    labels mark parallel-N runs; with `mark_memory_optimized`, a gray ring
    around both markers marks memory-optimized runs. By default: hollow marker = `default` model, filled = `calibrated`.
    With `emphasize_default`, the default model is drawn prominently
    (filled, larger, solid dark trend) and the calibrated one recessive
    (hollow, lighter, smaller, light dashed trend). With `trends`, a
    least-squares line per model through its run means, labelled directly
    in the middle of the widest gap between runs (default above its line,
    calibrated below, so the labels stay apart); a None label skips that
    model's line.

    Line widths / marker edges are chosen so that, after _save_fig's
    scale-down to 170 mm (~0.54x), every stroke stays within GigaScience's
    0.25-1 pt."""
    keys = ["machine", "version", "run", "pipeline"]
    base = means[means["model"] == default]
    cal_means = means[means["model"] == calibrated]
    cal = cal_means.set_index(keys)["y"]

    if emphasize_default:
        # (linestyle, line color, line width, label color) per model
        trend_styles = [("-", "0.3", 1.5, "0.25"), ("--", "0.65", 1.1, "0.5")]
    else:
        trend_styles = [("--", "0.45", 1.2, "0.35"), ("-", "0.45", 1.2, "0.35")]
    if trends:
        for trend_data, (linestyle, line_color, lw, label_color), label, label_va in [
            (base, trend_styles[0], trends[0], "bottom"),
            (cal_means, trend_styles[1], trends[1], "top"),
        ]:
            if label is None or len(trend_data) < 2:
                continue
            _draw_trend_line(
                ax, trend_data["x"], trend_data["y"], label, linestyle,
                line_color, lw, label_color, label_va,
            )

    for _, r in base.iterrows():
        color = MACHINE_PALETTE[r["machine"].capitalize()]
        marker = PIPELINE_MARKERS.get(r["pipeline"], "o")
        y_cal = cal.get(tuple(r[k] for k in keys))
        prominent = dict(
            marker=marker, s=170, facecolors=color, edgecolors="white",
            linewidths=0.8, zorder=4,
        )
        if emphasize_default:
            # Smaller markers than the standalone figure: the 4-panel
            # layout has less room per panel and several runs sit close
            # together (e.g. repeats at almost the same utilization).
            default_style = dict(prominent, s=120)
            calibrated_style = dict(
                marker=marker, s=80, facecolors="white",
                edgecolors=to_rgba(color, 0.6), linewidths=1.3, zorder=3,
            )
        else:
            default_style = dict(
                marker=marker, s=150, facecolors="white", edgecolors=color,
                linewidths=1.8, zorder=3,
            )
            calibrated_style = prominent
        if y_cal is not None:
            ax.plot(
                [r["x"], r["x"]], [r["y"], y_cal], color=color,
                linewidth=1.5 if emphasize_default else 1.8,
                alpha=0.35 if emphasize_default else 0.5, zorder=2,
            )
            ax.scatter([r["x"]], [y_cal], **calibrated_style)
        ax.scatter([r["x"]], [r["y"]], **default_style)
        if mark_memory_optimized and "memory-optimized" in r["run"]:
            for y in (r["y"], y_cal):
                if y is not None:
                    ax.scatter(
                        [r["x"]], [y], marker="o", s=420, facecolors="none",
                        edgecolors="0.25", linewidths=1.0, zorder=5,
                    )
        if label_parallel and "parallel-" in r["run"]:
            top = r["y"] if y_cal is None else max(r["y"], y_cal)
            ax.annotate(
                f"{r['run'].rsplit('parallel-', 1)[1]}×", xy=(r["x"], top), xytext=(0, 12),
                textcoords="offset points", ha="center", va="bottom",
                fontsize=15, color="0.25",
            )
    _zero_line(ax)
    ax.tick_params(axis="both", labelsize=17)


def _pipeline_and_machine_handles(pipelines):
    pipeline_handles = [
        _legend_marker(
            marker=marker, markerfacecolor="0.4", markeredgecolor="white",
            label=f"  {_pipeline_label(pipeline)}",
        )
        for pipeline, marker in PIPELINE_MARKERS.items()
        if pipeline in set(pipelines)
    ]
    machine_handles = [
        _legend_marker(
            marker="o", markerfacecolor=color, markeredgecolor="white",
            label=f"  {machine}",
        )
        for machine, color in MACHINE_PALETTE.items()
    ]
    return pipeline_handles, machine_handles


def _default_and_calibrated_handles(
    default_label, calibrated_label, emphasize_default=False
):
    filled = dict(marker="o", markerfacecolor="0.3", markeredgecolor="white")
    if emphasize_default:
        hollow = dict(
            marker="o", markerfacecolor="white", markeredgecolor=to_rgba("0.3", 0.6),
            markeredgewidth=1.4, markersize=9,
        )
        return [
            _legend_marker(**filled, label=f"  {default_label}"),
            _legend_marker(**hollow, label=f"  {calibrated_label}"),
        ]
    hollow = dict(
        marker="o", markerfacecolor="white", markeredgecolor="0.3",
        markeredgewidth=1.8,
    )
    return [
        _legend_marker(**hollow, label=f"  {default_label}"),
        _legend_marker(**filled, label=f"  {calibrated_label}"),
    ]


# ── Combined estimation-accuracy overview (panels a + b) ──────────────────────


def _draw_cpu_usage_error_panel(ax, data):
    """CPU utilization vs. TDP CPU-energy error, one point per run; returns
    the legend handles (pipelines, machines)."""
    # TDP rows only (the linear fit is shown in plot_calibration_figure).
    # One point per run (mean over its replicates).
    run_means = (
        data[data["model"] == "TDP"]
        .groupby(["machine", "version", "run", "pipeline"])[
            ["cpu_utilization_pct", "err_pct"]
        ]
        .mean()
        .reset_index()
    )
    for (m, pipeline), sub in run_means.groupby(["machine", "pipeline"]):
        ax.scatter(
            sub["cpu_utilization_pct"],
            sub["err_pct"],
            color=MACHINE_PALETTE[m.capitalize()],
            marker=PIPELINE_MARKERS.get(pipeline, "o"),
            s=110,
            alpha=0.9,
            edgecolor="white",
            linewidth=0.8,
        )
    _draw_trend_line(
        ax, run_means["cpu_utilization_pct"], run_means["err_pct"], "TDP trend"
    )
    _zero_line(ax)
    ax.set_xlabel("CPU utilization [%]", fontsize=18)
    ax.set_ylabel("CPU err. vs. RAPL-cpu-prop [%]", fontsize=18)
    ax.tick_params(axis="both", labelsize=17)

    machine_handles = [
        Line2D(
            [0], [0], marker="o", linestyle="none", markersize=8,
            markerfacecolor=color, markeredgecolor="white", label=f"  {mach}",
        )
        for mach, color in MACHINE_PALETTE.items()
    ]
    pipeline_handles = [
        Line2D(
            [0], [0], marker=marker, linestyle="none", markersize=8,
            markerfacecolor="0.4", markeredgecolor="white",
            label=f"  {_pipeline_label(pipeline)}",
        )
        for pipeline, marker in PIPELINE_MARKERS.items()
        if pipeline in data["pipeline"].unique()
    ]
    return pipeline_handles, machine_handles


def plot_estimation_accuracy_overview(
    acc: pd.DataFrame,
    trace_df: pd.DataFrame,
    cpu_usage_vs_error_data: pd.DataFrame,
    machine: str = "firefly",
    pipeline_order: list[str] = PIPELINE_ORDER,
    save: bool = False,
    save_dir: str = "out/figures",
    save_name: str = "estimation_accuracy_overview",
) -> plt.Figure:
    """
    Two-panel overview figure for the estimation-accuracy section: (a)
    proportional-idle energy components (RAPL / Wattmeter / nf-co2footprint,
    CPU + memory) for a single machine, with proportional idle
    attribution; (b) measured CPU utilization vs. TDP
    CPU-energy error against RAPL-cpu-prop, one point per run (mean over its
    repeats; see load_cpu_usage_vs_error_data), with a least-squares TDP
    trend line through the run means.

    Font sizes here are intentionally large for legibility:
    _save_fig's max_width_mm=170 (the GigaScience double-column
    width) uniformly shrinks the whole page, fonts included, and this
    two-panel-plus-external-legends layout is wide enough pre-scaling that
    default-sized text would end up under the ~7pt legibility floor at final
    print size.
    """
    fig, (ax_a, ax_b) = plt.subplots(1, 2, figsize=(13, 8.5))

    # ── Panel (a): proportional energy components, single machine ──────────
    handles_a, headers_a = _draw_energy_components_panel(
        ax_a, acc, trace_df, machine, pipeline_order
    )
    ax_a.set_title(machine.capitalize(), fontsize=19)

    # Not tight_layout(): it doesn't know about the legends hung below the
    # axes, so it would let them collide with tick labels. Explicit margins
    # instead, reserving bottom space for the legends. Both panels' legends
    # hang from the same figure-level y (LEGEND_TOP), centred under their own
    # axes, so their tops line up.
    LEGEND_TOP = 0.34
    fig.subplots_adjust(left=0.08, right=0.98, bottom=0.44, top=0.92, wspace=0.3)
    leg_a = ax_a.legend(
        handles=handles_a,
        loc="upper center",
        bbox_to_anchor=(ax_a.get_position().x0 + ax_a.get_position().width / 2, LEGEND_TOP),
        bbox_transform=fig.transFigure,
        ncol=2,
        columnspacing=1.4,
        handlelength=1.2,
        fontsize=16,
        frameon=False,
    )
    _bold_headers(leg_a, headers_a)

    # ── Panel (b): CPU utilization vs. error, all runs ──────────────────────
    pipeline_handles, machine_handles = _draw_cpu_usage_error_panel(
        ax_b, cpu_usage_vs_error_data
    )

    # One two-column legend in the same header+items style as panel (a):
    # Pipeline (header + 3) fills the first column, Machine (header + 2) the
    # second -- matplotlib fills column-major, so no blank filler cells.
    leg_b = ax_b.legend(
        handles=[
            _legend_header("Pipeline"), *pipeline_handles,
            _legend_header("Machine"), *machine_handles,
        ],
        loc="upper center",
        bbox_to_anchor=(ax_b.get_position().x0 + ax_b.get_position().width / 2, LEGEND_TOP),
        bbox_transform=fig.transFigure,
        ncol=2,
        columnspacing=1.4,
        handlelength=1.2,
        fontsize=16,
        frameon=False,
    )
    _bold_headers(leg_b, {"Pipeline", "Machine"})

    _panel_label(ax_a, "(a)", fontsize=19, dy=1.05)
    _panel_label(ax_b, "(b)", fontsize=19, dy=1.05)

    if save:
        _save_fig(fig, save_name, save_dir, max_width_mm=170)

    return fig


def plot_cpu_usage_vs_error(
    cpu_usage_vs_error_data: pd.DataFrame,
    save: bool = False,
    save_dir: str = "out/figures",
    save_name: str = "cpu_utilization_vs_tdp_error",
) -> plt.Figure:
    """Panel (b) of plot_estimation_accuracy_overview on its own, without
    title, wide, with the legend inside the axes (empty lower right), for
    presentation slides. Saved as .pdf and .png."""
    fig, ax = plt.subplots(figsize=(11, 5.6))
    pipeline_handles, machine_handles = _draw_cpu_usage_error_panel(
        ax, cpu_usage_vs_error_data
    )
    # Plainer than the paper's "RAPL-cpu-prop" for a talk.
    ax.set_ylabel("CPU error vs. RAPL reference [%]", fontsize=18)
    leg = ax.legend(
        handles=[
            _legend_header("Pipeline"), *pipeline_handles,
            _legend_header("Machine"), *machine_handles,
        ],
        loc="lower right", ncol=2, columnspacing=1.4, handlelength=1.2,
        fontsize=15, frameon=False,
    )
    _bold_headers(leg, {"Pipeline", "Machine"})
    fig.tight_layout()

    if save:
        _save_fig(fig, save_name, save_dir)
    return fig


# ── Calibration figure: CPU and memory, default -> calibrated ────────────────


def plot_calibration_figure(
    cpu_usage_vs_error_data: pd.DataFrame,
    memory_error_data: pd.DataFrame,
    save: bool = False,
    save_dir: str = "out/figures",
    save_name: str = "calibration_effect",
) -> plt.Figure:
    """
    Effect of machine-specific calibration, one vertical pair per run (mean
    over its repeats) from the default estimate to the calibrated one:

    (a) CPU: error vs. RAPL-cpu-prop against CPU utilization, TDP -> linear
        fit, all runs in `cpu_usage_vs_error_data`.
    (b) Memory: error vs. RAPL-mem-prop against requested memory (mean
        requested concurrent memory / machine memory, the scale behind
        RAPL-mem-prop), default 0.3725 W/GB -> machine-specific constant
        (`memory_error_data` from paper_tables.load_memory_error_data; only
        machines with a RAPL memory domain).

    The plugin's default models are drawn prominently (filled markers) and
    the calibrated ones recessively (hollow, pale). Layout, fonts and legend style follow
    plot_estimation_accuracy_overview; the 13-inch canvas is scaled to
    GigaScience's 170 mm width on save.
    """
    fig, (ax_a, ax_b) = plt.subplots(1, 2, figsize=(13, 7.0))
    # Not tight_layout(): it doesn't know about the figure-level legend hung
    # below the axes. Explicit margins instead, reserving space for it.
    fig.subplots_adjust(left=0.08, right=0.98, bottom=0.36, top=0.91, wspace=0.3)

    _draw_paired_errors(
        ax_a,
        _run_means(cpu_usage_vs_error_data, "cpu_utilization_pct"),
        "TDP",
        "Linear fit",
        # No trend lines here: the TDP trend is shown in
        # plot_estimation_accuracy_overview (b), and the linear-fit error
        # depends mainly on the reserved share rather than utilization (see
        # plot_cpu_power_requested_cores).
        trends=False,
        emphasize_default=True,
        label_parallel=False,
    )
    ax_a.set_title("CPU", fontsize=19)
    ax_a.set_xlabel("CPU utilization [%]", fontsize=18)
    ax_a.set_ylabel("CPU err. vs. RAPL-cpu-prop [%]", fontsize=18)

    _draw_paired_errors(
        ax_b,
        _run_means(memory_error_data, "mem_share_pct"),
        "Default constant",
        "Machine-specific constant",
        trends=False,
        emphasize_default=True,
    )
    machines_b = ", ".join(
        m.capitalize() for m in sorted(memory_error_data["machine"].unique())
    )
    ax_b.set_title(f"Memory ({machines_b})", fontsize=19)
    ax_b.set_xlabel("Requested memory [%]", fontsize=18)
    ax_b.set_ylabel("Mem. err. vs. RAPL-mem-prop [%]", fontsize=18)
    lo, hi = ax_b.get_xlim()
    ax_b.set_xlim(lo - 0.15 * (hi - lo), hi + 0.15 * (hi - lo))

    # Shared legend below both panels: side-by-side blocks so each group
    # stays in one column.
    pipeline_handles, machine_handles = _pipeline_and_machine_handles(
        pd.concat(
            [cpu_usage_vs_error_data["pipeline"], memory_error_data["pipeline"]]
        ).unique()
    )
    blocks = [
        (
            "Estimate",
            _default_and_calibrated_handles(
                "default (TDP / 0.3725 W/GB)",
                "calibrated (linear fit / machine const.)",
                emphasize_default=True,
            ),
            0.06,
        ),
        ("Machine", machine_handles, 0.47),
        ("Pipeline", pipeline_handles, 0.66),
    ]
    for header, handles, x in blocks:
        leg = fig.legend(
            handles=[_legend_header(header), *handles],
            loc="upper left",
            bbox_to_anchor=(x, 0.22),
            handlelength=1.2,
            fontsize=16,
            frameon=False,
        )
        _bold_headers(leg, {header})

    _panel_label(ax_a, "(a)", fontsize=19, dy=1.05)
    _panel_label(ax_b, "(b)", fontsize=19, dy=1.05)

    if save:
        _save_fig(fig, save_name, save_dir, max_width_mm=170)
    return fig


# ── nf-co2footprint vs. Ichnos+: idle attribution (two panels) ────────────────


def plot_idle_attribution_comparison(
    model_acc: pd.DataFrame,
    parallel_errors: pd.DataFrame,
    machine: str = "ramses",
    pipeline: str = "rnaseq",
    runs: list[str] | None = None,
    version: str = "4.1",
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
    save_name: str = "idle_attribution_comparison",
) -> plt.Figure:
    """
    nf-co2footprint vs. Ichnos+: the same fitted linear CPU power model with
    proportional vs. full-machine idle attribution.

    (a) One single run (`machine` / `pipeline`), CPU energy split into
        active/dynamic (solid) and idle (light): RAPL-cpu-prop next to
        nf-co2footprint's linear-fit estimate (idle charged per reserved
        core), and RAPL-cpu-total next to Ichnos+ (full idle). Same numbers
        as _compute_single_run_model_data; the
        label above each estimate is its error vs. its reference.
    (b) CPU error vs. number of concurrent instances (`parallel_errors` from
        paper_tables.load_parallel_errors): nf-co2footprint's linear fit vs.
        RAPL-cpu-prop, replicates as dots, mean ± SD. Ichnos+ (vs.
        RAPL-cpu-total) assumes exclusive use of the machine: its single
        instance is drawn like nf-co2footprint, the concurrent instances
        hollow with a dashed line, as a hypothetical application outside its
        intended use.

    Colors: measurements gray, nf-co2footprint linear fit orange, Ichnos+
    purple; 13-inch canvas scaled to 170 mm on save, legend below.
    """
    if runs is None:
        runs = ["standard", "heavy"]
    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"
    ichnos_color = MODEL_COLOR["Ichnos (baseline)"]
    gray = "0.45"

    row = _compute_single_run_model_data(
        machine, pipeline, model_acc, runs, version, base_dir, ts_dir, "linear"
    )
    fig, (ax_a, ax_b) = plt.subplots(1, 2, figsize=(13, 7.2))
    fig.subplots_adjust(left=0.08, right=0.98, bottom=0.36, top=0.9, wspace=0.3)

    # (a) energy decomposition: (reference, estimate) pair per convention
    bars = [
        ("RAPL-cpu-\nprop", gray, row["rapl_workflow"], row["rapl_idle_alloc"], None),
        (
            "nf-co2-\nfootprint",
            _ORANGE,
            row["linear_dynamic_Wh"],
            row["linear_idle_alloc_Wh"],
            row["rapl_workflow"] + row["rapl_idle_alloc"],
        ),
        ("RAPL-cpu-\ntotal", gray, row["rapl_workflow"], row["rapl_idle_full"], None),
        (
            "Ichnos+",
            ichnos_color,
            row["linear_dynamic_Wh"],
            row["linear_idle_full_Wh"],
            row["rapl_workflow"] + row["rapl_idle_full"],
        ),
    ]
    x = np.array([0, 1, 2.4, 3.4])
    for xi, (_, color, active, idle, ref) in zip(x, bars):
        ax_a.bar(xi, active, width=0.8, color=color, alpha=0.95, zorder=2)
        ax_a.bar(xi, idle, width=0.8, bottom=active, color=color, alpha=0.3, zorder=2)
        if ref is not None:
            total = active + idle
            ax_a.annotate(
                f"{100 * (total - ref) / ref:+.0f}%".replace("-", "−"),
                xy=(xi, total), xytext=(0, 4), textcoords="offset points",
                ha="center", va="bottom", fontsize=16, color="0.15",
            )
    ax_a.set_xticks(x)
    ax_a.set_xticklabels([b[0] for b in bars], fontsize=16)
    ax_a.tick_params(axis="x", length=0)
    ax_a.tick_params(axis="y", labelsize=17)
    ax_a.set_ylabel("CPU energy [Wh]", fontsize=18)
    ax_a.margins(y=0.12)
    for x_mid, text in [(0.5, "proportional idle"), (2.9, "full-machine idle")]:
        ax_a.text(
            x_mid, 1.0, text, transform=ax_a.get_xaxis_transform(), ha="center",
            va="bottom", fontsize=16, color="0.3", style="italic",
        )
    ax_a.axvline(1.7, color="0.85", linewidth=1.0, zorder=0)
    ax_a.set_title(
        f"{machine.capitalize()}, {_pipeline_label(pipeline)}", fontsize=19, pad=30
    )

    # (b) error vs. concurrent instances
    rng = np.random.default_rng(42)
    instances = sorted(parallel_errors["instances"].unique())

    def _series(model, color, offset, ns, hollow):
        d = parallel_errors[parallel_errors["model"] == model]
        means = []
        for n in ns:
            sub = d.loc[d["instances"] == n, "err_pct"]
            ax_b.scatter(
                n + offset + rng.uniform(-0.05, 0.05, len(sub)), sub,
                facecolors="none" if hollow else color, edgecolors=color,
                s=45, alpha=0.6, linewidths=1.0 if hollow else 0.6, zorder=3,
            )
            ax_b.errorbar(
                n + offset, sub.mean(), yerr=sub.std(ddof=1), fmt="o", color=color,
                markerfacecolor="white" if hollow else color,
                markeredgecolor=color if hollow else "white",
                elinewidth=1.6, capsize=6, capthick=1.6, markersize=10,
                markeredgewidth=1.6 if hollow else 1.0, zorder=4,
            )
            means.append(sub.mean())
        return [n + offset for n in ns], means

    lin_x, lin_y = _series("Linear fit", _ORANGE, -0.1, instances, hollow=False)
    ax_b.plot(lin_x, lin_y, color=_ORANGE, linewidth=1.8, zorder=2)
    # Ichnos+ is designed for exclusive use of a machine: its single instance
    # is a real use case, the concurrent instances a hypothetical one.
    ich_x1, ich_y1 = _series("Ichnos+", ichnos_color, 0.1, instances[:1], hollow=False)
    ich_xn, ich_yn = _series("Ichnos+", ichnos_color, 0.1, instances[1:], hollow=True)
    ax_b.plot(ich_x1 + ich_xn, ich_y1 + ich_yn, color=ichnos_color, linewidth=1.6,
              linestyle="--", zorder=2)
    _zero_line(ax_b)
    ax_b.set_xticks(instances)
    ax_b.set_xticklabels([str(n) for n in instances], fontsize=17)
    ax_b.tick_params(axis="x", length=0)
    ax_b.tick_params(axis="y", labelsize=17)
    ax_b.set_xlabel("Concurrent instances", fontsize=18)
    ax_b.set_ylabel("CPU err. vs. reference [%]", fontsize=18)
    ax_b.set_title("Ramses, nf-core/taxprofiler", fontsize=19, pad=30)

    def _patch(color, alpha, label):
        return mpatches.Patch(facecolor=color, alpha=alpha, label=label)

    blocks = [
        (
            "Energy (a)",
            [_patch("0.45", 0.95, "  workflow / dynamic"), _patch("0.45", 0.3, "  idle")],
            0.07,
        ),
        (
            "Estimate vs. reference (a, b)",
            [
                Line2D([0], [0], color=_ORANGE, linewidth=1.8, marker="o",
                       markersize=9, markeredgecolor="white",
                       label="  nf-co2footprint (linear fit) vs. RAPL-cpu-prop"),
                Line2D([0], [0], color=ichnos_color, linestyle="none", marker="o",
                       markersize=9, markeredgecolor="white",
                       label="  Ichnos+ (linear) vs. RAPL-cpu-total, single instance"),
                Line2D([0], [0], color=ichnos_color, linewidth=1.6, linestyle="--",
                       marker="o", markersize=9, markerfacecolor="white",
                       markeredgecolor=ichnos_color,
                       label="  Ichnos+, concurrent (outside intended use)"),
            ],
            0.32,
        ),
    ]
    for header, handles, x0 in blocks:
        leg = fig.legend(
            handles=[_legend_header(header), *handles], loc="upper left",
            bbox_to_anchor=(x0, 0.2), handlelength=2.0, fontsize=16, frameon=False,
        )
        _bold_headers(leg, {header})

    _panel_label(ax_a, "(a)", fontsize=19, dy=1.12)
    _panel_label(ax_b, "(b)", fontsize=19, dy=1.12)

    if save:
        _save_fig(fig, save_name, save_dir, max_width_mm=170)
    return fig
