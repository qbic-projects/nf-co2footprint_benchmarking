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
_BLUE = "#0072B2"
_SKY_BLUE = "#56B4E9"
_GREEN = "#009E73"
_ORANGE = "#E69F00"
_VERMILLION = "#D55E00"
_PINK = "#CC79A7"

METHOD_COLOR = {
    "RAPL": _BLUE,
    "Wattmeter": _SKY_BLUE,
    "Plugin (post-run TDP)": _GREEN,
    "Plugin session": _ORANGE,
}

IO_COLOR = _SKY_BLUE
PLUGIN_COLOR = METHOD_COLOR["Plugin (post-run TDP)"]
SESSION_COLOR = METHOD_COLOR["Plugin session"]

MODEL_COLOR = {
    "TDP": METHOD_COLOR["Plugin (post-run TDP)"],
    "Linear fit (realistic K)": IO_COLOR,
    "Ichnos (baseline)": "#6C329F",  # used for the Ichnos+ bar in plot_model_comparison_bars
    "Ichnos (min-max)": "#22C4B5",  # unused: never read for an active plot's color
    "Ichnos (linear)": _BLUE,
}

PIPELINE_PALETTE = {
    "detaxizer": _BLUE,
    "taxprofiler": _PINK,
    "rnaseq": _GREEN,
    "demo": _ORANGE,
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

# Idle-attribution-convention dot plot (plot_idle_attribution_explainer):
# per-convention dot color keyed by attribution method. Deliberately NOT tied
# to METHOD_COLOR/PLUGIN_COLOR/IO_COLOR (unlike everywhere else in this file)
# -- kept at their original pre-Okabe-Ito values because this specific plot's
# colors were preferred as-is.
IDLE_ATTRIBUTION_COLORS = {"ichnos": "#CA2356", "alloc": "#EB6834", "tdp": "#D268B2"}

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
    """Create save_dir if needed and write fig to {save_dir}/{filename}.pdf.

    max_width_mm: if given, uniformly scale the saved page down to this width
    (see _scale_pdf_to_width) -- only use on figures already verified to stay
    legible (>=7pt text) at that width, since this scales everything, fonts
    included.
    """
    os.makedirs(save_dir, exist_ok=True)
    path = os.path.join(save_dir, f"{filename}.pdf")
    fig.savefig(path, dpi=dpi, bbox_inches="tight")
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
    """Draw grouped stacked bars with scatter points for individual observations.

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
            total_vals = None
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
                total_vals = (
                    pdf[col].fillna(0)
                    if total_vals is None
                    else total_vals + pdf[col].fillna(0)
                )

            if total_vals is not None:
                scatter_xy = (
                    ([xpos] * len(total_vals), total_vals)
                    if orientation == "vertical"
                    else (total_vals, [xpos] * len(total_vals))
                )
                ax.scatter(
                    *scatter_xy,
                    color="0.15",
                    s=20,
                    alpha=0.7,
                    zorder=3,
                    linewidths=0,
                )
    return x


# ── Energy component plots ────────────────────────────────────────────────────


def plot_energy_components(
    acc: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    separate_pipelines: list[str] | None = None,
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
    proportional: bool = False,
) -> plt.Figure:
    """
    Stacked bar chart of RAPL/Wattmeter (workflow + baseline) and Plugin (CPU + memory)
    per pipeline, one panel per machine. Pipelines in `separate_pipelines` get their own
    panel(s) at the right with an independent y-axis; the remaining pipelines share y-axis
    across machines.
    """
    if separate_pipelines is None:
        separate_pipelines = ["rnaseq"]

    machines = sorted(acc["machine"].unique())

    has_session = (
        "Session_CPU[Wh]" in acc.columns and acc["Session_CPU[Wh]"].notna().any()
    )
    has_rapl_mem = (
        "RAPL_memory_workflow[Wh]" in acc.columns
        and acc["RAPL_memory_workflow[Wh]"].notna().any()
    )

    plugin_label = "nf-co2footprint" if proportional else "Plugin workflow"
    idle_pkg_label = "  idle (pkg_prop)" if proportional else "  idle (pkg)"
    idle_ram_label = "  idle (ram_prop)" if proportional else "  idle (ram)"
    idle_label = "  idle (prop)" if proportional else "  idle"

    # Uniform alpha applied to every fill (workflow, idle, CPU/memory alike)
    # so relative contrast between segments is unchanged, just less/more
    # transparent overall.
    ALPHA_SCALE = 0.95
    a = lambda x: x * ALPHA_SCALE

    def _rapl_segments(mdf):
        if (
            has_rapl_mem
            and "RAPL_memory_workflow[Wh]" in mdf.columns
            and mdf["RAPL_memory_workflow[Wh]"].notna().any()
        ):
            return [
                ("RAPL_workflow[Wh]", a(1.00), None),
                ("RAPL_baseline[Wh]", a(0.30), None),
                ("RAPL_memory_workflow[Wh]", a(1.00), "////"),
                ("RAPL_memory_baseline[Wh]", a(0.30), "////"),
            ]
        return [
            ("RAPL_workflow[Wh]", a(1.00), None),
            ("RAPL_baseline[Wh]", a(0.30), None),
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
                    ("Wattmeter_workflow[Wh]", a(1.00), None),
                    ("Wattmeter_baseline[Wh]", a(0.30), None),
                ],
            },
            {
                "label": plugin_label,
                "color": PLUGIN_COLOR,
                "segments": [
                    ("Plugin_CPU[Wh]", a(0.85), None),
                    ("Plugin_memory[Wh]", a(0.85), "////"),
                ],
            },
        ]
        if has_session:
            groups.append(
                {
                    "label": "Plugin session",
                    "color": SESSION_COLOR,
                    "segments": [
                        ("Session_CPU[Wh]", a(0.85), None),
                        ("Session_memory[Wh]", a(0.85), "////"),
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
        ax.set_xticklabels([_pipeline_tick_label(p) for p in pipes], fontsize=17)
        ax.set_ylabel("Energy [Wh]", fontsize=17)
        ax.tick_params(axis="y", labelsize=17)
        label = machine.capitalize()
        if any(p in separate_pipelines for p in pipes):
            label += f" ({', '.join(pipes)})"
        ax.set_title(label, fontsize=18)

    # Legend inside the last (rightmost) subplot
    _H = lambda lbl: mpatches.Patch(facecolor="none", edgecolor="none", label=lbl)

    def _patch(fc, alpha, lbl, hatch=None):
        return mpatches.Patch(
            facecolor=fc,
            alpha=alpha,
            hatch=hatch,
            label=lbl,
        )

    rapl_handles = [_H("RAPL")]
    if has_rapl_mem:
        rapl_handles += [
            _patch(METHOD_COLOR["RAPL"], a(1.00), "  pkg"),
            _patch(METHOD_COLOR["RAPL"], a(1.00), "  ram", hatch="////"),
            _patch(METHOD_COLOR["RAPL"], a(0.30), idle_pkg_label),
            _patch(METHOD_COLOR["RAPL"], a(0.30), idle_ram_label, hatch="////"),
        ]
    else:
        rapl_handles += [
            _patch(METHOD_COLOR["RAPL"], a(1.00), "  workflow"),
            _patch(METHOD_COLOR["RAPL"], a(0.30), "  idle baseline"),
        ]
    wattmeter_handles = [
        _H("Wattmeter"),
        _patch(METHOD_COLOR["Wattmeter"], a(1.00), "  workflow"),
        _patch(METHOD_COLOR["Wattmeter"], a(0.30), idle_label),
    ]
    plugin_handles = [
        _H(plugin_label),
        _patch(PLUGIN_COLOR, a(0.85), "  CPU"),
        _patch(PLUGIN_COLOR, a(0.85), "  memory", hatch="////"),
    ]
    session_handles = []
    if has_session:
        session_handles = [
            _H("Plugin session"),
            _patch(SESSION_COLOR, a(0.85), "  CPU"),
            _patch(SESSION_COLOR, a(0.85), "  memory", hatch="////"),
        ]

    # Three-column legend: RAPL, Wattmeter, nf-co2footprint(+session) each in
    # their own column, side by side -- padded with blank spacers so every
    # column has the same row count (matplotlib fills ncol column-major, so
    # uneven columns would spill into each other).
    columns = [rapl_handles, wattmeter_handles, plugin_handles + session_handles]
    max_rows = max(len(col) for col in columns)
    for col in columns:
        col.extend(_H("") for _ in range(max_rows - len(col)))
    handles = [h for col in columns for h in col]

    bold_labels = {"RAPL", "Wattmeter", plugin_label, "Plugin session"}
    fig.tight_layout()
    # subplots_adjust (not tight_layout's rect, which doesn't reflow axes to
    # fill it here) sets how much room the axes leave at top; the legend's
    # anchor sits a fixed gap above that so it clears the panel titles, outside
    # the axes entirely so it can never overlap the bars.
    axes_top = 0.8
    fig.subplots_adjust(top=axes_top)
    leg = fig.legend(
        handles=handles,
        title="Method / component",
        loc="lower center",
        bbox_to_anchor=(0.5, axes_top + 0.05),
        handlelength=1.0,
        fontsize=16,
        title_fontsize=17,
        ncol=3,
        columnspacing=0.7,
        frameon=False,
    )
    for text in leg.get_texts():
        if text.get_text() in bold_labels:
            text.set_fontweight("bold")

    if title is not None:
        fig.suptitle(title)

    if save:
        _save_fig(fig, "energy_components", save_dir, max_width_mm=170)

    return fig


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
    session-level view). Shared by plot_energy_components_proportional and
    plot_paper_figure1's panel (a).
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


def plot_energy_components_proportional(
    acc: pd.DataFrame,
    trace_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    separate_pipelines: list[str] | None = None,
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    Like plot_energy_components, but CPU idle is scaled by
    mean(cpus_concurrent) / total_logical_cores and memory idle is scaled
    by mean(memory_concurrent) / total_memory per (machine, pipeline).
    """
    scaled = _scale_energy_components_proportional(acc, trace_df)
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
    fit_method: str = "linear",
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    Dot plot: one row per (machine, pipeline), one colored dot per
    idle-attribution convention, x = that convention's model estimate vs. its
    own matched RAPL reference: the mean of the per-repeat percentage errors
    (MPE), as everywhere else in the paper. A thin line spans each row's
    min-to-max dot to show the convention-to-convention spread at a glance.

    `fit_method` selects which Ichnos+ calibration fit is shown: "linear"
    (unconstrained regression through all calibration points) or "minmax"
    (straight line through just the idle and full-load calibration points).
    The allocated-cores dot uses the linear-fit plugin model either way.

    Three conventions per row (the "Ichnos+" and "nf-co2footprint, full
    active-time" conventions are numerically identical -- same dynamic/idle
    terms, differing only in which tool's naming convention is applied -- so
    only one is shown; the point that they coincide is instead made in text):

    - Ichnos+ (full active-time): Ichnos+'s own raw (non-idle-adjusted) fit
      for the dynamic term; idle = intercept x full wall-clock run duration,
      matching Ichnos+'s exclusive-machine-ownership convention.
    - nf-co2footprint (allocated cores): the same Ichnos+ fit for the
      dynamic term, but idle = intercept x mean *allocated* concurrent cores
      / machine cores — the plugin's actual idle-attribution convention.
    - nf-co2footprint (TDP, allocated cores): the plugin's own TDP model
      (tdp_per_core x measured cores, no fitted intercept — so no idle is
      added on the estimate side at all); compared against RAPL-pkg-prop,
      i.e. RAPL idle scaled by mean *allocated* concurrent cores / machine
      cores, the same reference as the allocated-cores dot and the tables.
    """
    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if fit_method not in ("linear", "minmax"):
        raise ValueError(f"fit_method must be 'linear' or 'minmax', got {fit_method!r}")
    ichnos_model_name = {"linear": "Ichnos (linear)", "minmax": "Ichnos (min-max)"}[
        fit_method
    ]
    fit_label = {"linear": "linear fit", "minmax": "min-max"}[fit_method]

    model_acc = model_acc.copy()
    model_acc["pipeline"] = model_acc["pipeline"].astype(str)
    model_acc["model"] = model_acc["model"].astype(str)

    # Each convention: (legend label, color key, plugin/Ichnos+ model whose
    # reported CPU energy is the estimate, trace column scaling RAPL's idle
    # baseline for the matched reference -- None = full idle, i.e.
    # RAPL-pkg-total). "nf-co2footprint (full active-time)" is deliberately
    # omitted: it is numerically identical to "Ichnos+" (same dynamic/idle
    # terms, just a different tool's naming convention), so plotting both
    # would draw two overlapping dots; that equivalence is instead stated in
    # the docstring and caption.
    conventions = [
        (f"Ichnos+ ({fit_label}, full active-time)", "ichnos", ichnos_model_name, None),
        (
            f"nf-co2footprint ({fit_label}, requested cores)",
            "alloc",
            "Linear fit",
            "cpus_concurrent",
        ),
        ("nf-co2footprint (TDP, requested cores)", "tdp", "TDP", "cpus_concurrent"),
    ]

    machines = sorted(runs.keys())
    pipelines_by_machine = {}
    rows_data = {}

    for machine in machines:
        threads = MACHINE_CORES[machine]

        trace_frames, rapl_frames = [], []
        for run_name in runs[machine]:
            summaries = base_dir / machine / version[machine] / run_name / "summaries"
            pt = summaries / "summary_execution_trace_runs.tsv"
            pr = summaries / "summary_rapl_runs.tsv"
            if pt.exists():
                trace_frames.append(pd.read_csv(pt, sep="\t"))
            if pr.exists():
                rapl_frames.append(pd.read_csv(pr, sep="\t").assign(run=run_name))
        trace = pd.concat(trace_frames, ignore_index=True)
        trace = trace[trace["pipeline"] != "demo"]
        rapl = pd.concat(rapl_frames, ignore_index=True)
        rapl = rapl[rapl["pipeline"] != "demo"].copy()
        # Replicate numbering as in load_model_comparison_data (timestamp
        # order within run and pipeline), so each estimate is paired with
        # the RAPL measurement of the same run.
        rapl["timestamp"] = pd.to_datetime(rapl["timestamp"])
        rapl = rapl.sort_values(["run", "pipeline", "timestamp"])
        rapl["replicate"] = rapl.groupby(["run", "pipeline"]).cumcount() + 1
        rapl["rapl_idle"] = (
            rapl["total_energy_consumption[Wh]"] - rapl["energy_consumption[Wh]"]
        )

        scales = trace.groupby("pipeline", observed=True)[["cpus_concurrent"]].mean()
        scales /= threads

        pipes = [p for p in pipeline_order if p in scales.index]
        pipelines_by_machine[machine] = pipes

        # Per-repeat percentage error against the matched reference,
        # averaged per pipeline (MPE), as everywhere else in the paper.
        for _, ckey, model_name, scale_col in conventions:
            est = model_acc[
                (model_acc["model"] == model_name) & (model_acc["machine"] == machine)
            ][["run", "pipeline", "replicate", "Plugin_CPU[Wh]"]]
            m = est.merge(rapl, on=["run", "pipeline", "replicate"])
            scale = 1.0 if scale_col is None else m["pipeline"].map(scales[scale_col])
            ref = m["energy_consumption[Wh]"] + m["rapl_idle"] * scale
            m["err_pct"] = 100 * (m["Plugin_CPU[Wh]"] - ref) / ref
            for pipeline, mpe in m.groupby("pipeline")["err_pct"].mean().items():
                rows_data.setdefault((machine, pipeline), {})[ckey] = mpe

    row_keys = [(m, p) for m in machines for p in pipelines_by_machine[m]]
    row_labels = [f"{m.capitalize()} / {_pipeline_label(p)}" for m, p in row_keys]

    fig, ax = plt.subplots(figsize=(6.8, 0.55 * len(row_keys) + 1.3))

    for yi, key in enumerate(row_keys):
        row = rows_data[key]
        errs = []
        for _, ckey, _, _ in conventions:
            err_pct = row[ckey]
            errs.append(err_pct)
            ax.scatter(
                [err_pct],
                [yi],
                color=IDLE_ATTRIBUTION_COLORS[ckey],
                s=60,
                zorder=3,
                edgecolor="white",
                linewidth=0.6,
            )
        ax.plot([min(errs), max(errs)], [yi, yi], color="0.75", linewidth=1, zorder=1)

    # Separator between machine groups.
    n_firefly = len(pipelines_by_machine.get("firefly", []))
    if 0 < n_firefly < len(row_keys):
        ax.axhline(n_firefly - 0.5, color="0.85", linewidth=1, zorder=0)

    _zero_line(ax, vertical=True)
    ax.set_yticks(range(len(row_keys)))
    ax.set_yticklabels(row_labels)
    ax.invert_yaxis()
    ax.set_xlabel("Signed error vs. RAPL (matched reference) [%]", fontsize=12)

    legend_handles = [
        Line2D(
            [0],
            [0],
            marker="o",
            linestyle="none",
            markersize=8,
            markerfacecolor=IDLE_ATTRIBUTION_COLORS[ckey],
            markeredgecolor="white",
            label=conv_label,
        )
        for conv_label, ckey, _, _ in conventions
    ]
    fig.legend(
        handles=legend_handles,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.06),
        ncol=1,
        frameon=False,
        fontsize=10,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.82))

    if save:
        suffix = "" if fit_method == "linear" else f"_{fit_method}"
        _save_fig(
            fig, f"idle_attribution_explainer{suffix}", save_dir, max_width_mm=170
        )

    return fig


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
    fit and idle-attribution conventions as plot_idle_attribution_explainer,
    but for a single (machine, pipeline) rather than a full grid.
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


def plot_model_comparison_bars(
    model_acc: pd.DataFrame,
    runs: list[str],
    version: str = "4.1",
    machine: str = "ramses",
    pipeline: str = "rnaseq",
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    fit_method: str = "linear",
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    Two-panel bar comparison of CPU energy for one (machine, pipeline), each
    bar split into its dynamic (opaque) and idle (transparent) component
    where separable:

    (a) vs. RAPL-pkg-prop (idle scaled by mean allocated cores / machine
        cores): RAPL reference, the plugin's default TDP model (no separable
        idle term -- hatched to flag this), and the plugin's linear-fit
        model under its actual idle-attribution convention (allocated
        cores).
    (b) vs. RAPL-pkg-total (full, unscaled idle): RAPL reference, the same
        plugin linear-fit model but under Ichnos+'s full-active-time idle
        convention, and Ichnos+'s own linear-fit tool output -- the latter
        two are numerically identical by construction (shared slope/
        intercept fit; idle back-derived to match Ichnos+'s reported total),
        shown side by side to make that equivalence explicit.
    """
    if base_dir is None:
        base_dir = Path("out") / "measurements"
    if ts_dir is None:
        ts_dir = Path("dependencies") / "ichnos" / "data" / "ts"

    row = _compute_single_run_model_data(
        machine, pipeline, model_acc, runs, version, base_dir, ts_dir, fit_method
    )
    ichnos_color = MODEL_COLOR["Ichnos (baseline)"]

    fig, axes = plt.subplots(1, 2, figsize=(13, 6.6), sharey=True)
    bar_w = 0.6
    x = np.arange(3)

    def _stacked(ax, xi, dynamic, idle, color):
        ax.bar(xi, dynamic, width=bar_w, color=color, alpha=0.95)
        ax.bar(xi, idle, width=bar_w, bottom=dynamic, color=color, alpha=0.285)
        ax.annotate(
            f"{dynamic + idle:.0f}",
            xy=(xi, dynamic + idle),
            xytext=(0, 4),
            textcoords="offset points",
            ha="center",
            fontsize=16,
        )

    def _not_separable(ax, xi, val, color):
        ax.bar(xi, val, width=bar_w, color=color, alpha=0.85, hatch="xx", edgecolor="white", linewidth=0)
        ax.annotate(
            f"{val:.0f}",
            xy=(xi, val),
            xytext=(0, 4),
            textcoords="offset points",
            ha="center",
            fontsize=16,
        )

    ax = axes[0]
    _stacked(ax, x[0], row["rapl_workflow"], row["rapl_idle_alloc"], _BLUE)
    _not_separable(ax, x[1], row["tdp_total_Wh"], PLUGIN_COLOR)
    _stacked(ax, x[2], row["linear_dynamic_Wh"], row["linear_idle_alloc_Wh"], _ORANGE)
    ax.set_xticks(x)
    ax.set_xticklabels(["RAPL", "TDP", "Linear fit\n(alloc. idle)"], fontsize=17)
    ax.set_title("vs. RAPL-pkg-prop", fontsize=19)
    ax.margins(y=0.12)

    ax = axes[1]
    _stacked(ax, x[0], row["rapl_workflow"], row["rapl_idle_full"], _BLUE)
    _stacked(ax, x[1], row["linear_dynamic_Wh"], row["linear_idle_full_Wh"], _ORANGE)
    _stacked(
        ax, x[2], row["linear_dynamic_Wh"], row["linear_idle_full_Wh"], ichnos_color
    )
    ax.set_xticks(x)
    ax.set_xticklabels(["RAPL", "Linear fit\n(full idle)", "Ichnos+"], fontsize=17)
    ax.set_title("vs. RAPL-pkg-total", fontsize=19)
    ax.margins(y=0.12)

    axes[0].set_ylabel("CPU energy [Wh]", fontsize=18)
    for ax in axes:
        ax.tick_params(axis="y", labelsize=17)
        ax.tick_params(axis="x", length=0)
    _panel_label(axes[0], "(a)", fontsize=19, dy=1.05)
    _panel_label(axes[1], "(b)", fontsize=19, dy=1.05)

    legend_handles = [
        mpatches.Patch(facecolor="0.4", alpha=0.95, label="dynamic / workflow"),
        mpatches.Patch(facecolor="0.4", alpha=0.285, label="idle"),
        mpatches.Patch(
            facecolor="0.4", alpha=0.85, hatch="xx", edgecolor="white",
            linewidth=0, label="not separable (TDP)",
        ),
    ]
    # Not tight_layout(): it doesn't know about the figure-level legend hung
    # below the axes. Explicit margins instead, matching
    # plot_estimation_accuracy_overview's proportions.
    fig.subplots_adjust(left=0.1, right=0.98, bottom=0.26, top=0.9, wspace=0.12)
    fig.legend(
        handles=legend_handles,
        loc="upper center",
        bbox_to_anchor=(0.5 * (axes[0].get_position().x0 + axes[1].get_position().x1), 0.11),
        ncol=3,
        columnspacing=2.0,
        handlelength=1.6,
        handleheight=1.2,
        frameon=False,
        fontsize=16,
    )

    if save:
        _save_fig(
            fig, f"model_comparison_{machine}_{pipeline}", save_dir, max_width_mm=170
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
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    Turbostat DRAM power (RAMWatt) vs. CPU utilization, averaged across the
    3 CPUStress calibration runs for one machine — supports the claim that
    DRAM power draw is largely load-independent above light utilization.
    Half-width figure (85 mm) in the style of the other paper figures.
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

    # Half-width figure in the style of the other paper figures: 6.5-inch
    # canvas scaled to GigaScience's 85 mm column width, 16-19 pt fonts,
    # turbostress measurements in gray as in plot_power_model_curves.
    fig, ax = plt.subplots(figsize=(6.5, 5.6))
    ax.errorbar(
        avg["load"], avg["mean"], yerr=avg["std"], color="0.3", linewidth=1.6,
        marker="o", markersize=7, markeredgecolor="white", markeredgewidth=0.8,
        elinewidth=1.4, capsize=5, capthick=1.4,
    )
    ax.set_xlim(-3, 103)
    ax.set_ylim(bottom=0)
    ax.set_xlabel("CPU utilization [%]", fontsize=18)
    ax.set_ylabel("DRAM power [W]", fontsize=18)
    ax.tick_params(axis="both", labelsize=17)
    ax.set_title(machine.capitalize(), fontsize=19)
    fig.tight_layout()

    if save:
        _save_fig(fig, f"{machine}_dram_power_curve", save_dir, max_width_mm=85)

    return fig


def _draw_reservation_power_panel(ax, machine, base_dir, ts_dir):
    """CPU power attributed to a workflow vs. CPU utilization u for the two
    extreme reservations, from the turbostress curve P and the machine
    config. Solid = whole machine reserved (upper bound), dashed = reserved
    = used cores (lower bound; real tasks reserve more than they use); every
    real run lies between, depending on its reserved share s. The linear
    fit's range is shaded.

    Measured (RAPL-pkg-prop): (P(u) - P(0)) + P(0) x s, i.e. the raw curve
    for s = 1 and the proportional-idle spline for s = u. Plugin linear fit
    (per-core slope a, intercept b): a x cores x u + b x cores x s, i.e.
    Ichnos+'s line for s = 1 and a line through the origin for s = u. TDP
    does not depend on s."""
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
    ax.plot(100 * xs, ys, color=gray, linewidth=1.6, marker="o", markersize=5, zorder=3)
    ax.plot(100 * u, measured_used, color=gray, linewidth=1.6, linestyle="--", zorder=3)
    ax.plot(100 * u, linear_full, color=_ORANGE, linewidth=1.8, zorder=3)
    ax.plot(100 * u, linear_used, color=_ORANGE, linewidth=1.8, linestyle="--", zorder=3)
    ax.plot(100 * u, cfg["tdp_per_core"] * threads * u, color=MODEL_COLOR["TDP"],
            linewidth=1.8, zorder=3)

    ax.set_xlim(0, 100)
    ax.set_ylim(0, None)
    ax.set_xlabel("CPU utilization [%]", fontsize=18)
    ax.set_ylabel("CPU power attributed [W]", fontsize=18)
    ax.tick_params(axis="both", labelsize=17)
    ax.set_title(machine.capitalize(), fontsize=19)


def plot_power_model_curves(
    run_power: pd.DataFrame | None = None,
    base_dir: Path | None = None,
    ts_dir: Path | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    How the plugin's CPU power models attribute power to a workflow, per
    machine ((a) Firefly, (b) Ramses): CPU power attributed vs. CPU
    utilization for the measurement (turbostress, RAPL-pkg-prop
    convention), the machine-specific linear fit and the default TDP model,
    each for the two extreme reservations: the whole machine reserved
    (solid; upper bound, Ichnos+'s assumption) and reserved = used cores
    (dashed; lower bound). Real runs lie between, depending on their
    reserved share (see _draw_reservation_power_panel); TDP does not depend
    on it.

    Optional `run_power` (paper_tables.load_run_power, one or more machines)
    adds real runs to their machine's panel at their CPU utilization: measured RAPL-pkg-prop
    (gray dot) and the linear-fit estimate (orange dot) as average power
    over the run, joined by a thin line and labelled with the pipeline.

    Colors follow the other paper figures: TDP in the plugin's green, the
    linear fit in orange, measurements in gray.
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
                Line2D([0], [0], color=gray, linewidth=1.6, marker="o", markersize=5,
                       label="  measured (turbostress)"),
                Line2D([0], [0], color=_ORANGE, linewidth=1.8,
                       label="  linear fit (calibrated)"),
                Line2D([0], [0], color=MODEL_COLOR["TDP"], linewidth=1.8,
                       label="  TDP (default)"),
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
        _save_fig(fig, "cpu_power_model_curves", save_dir, max_width_mm=170)
    return fig


# ── Resource requirements plot ────────────────────────────────────────────────


def plot_resource_requirements(
    trace_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    title: str | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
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

    # Palette: full color = requested, lighter = used
    paired_palette = {}
    for m, c in machine_colors.items():
        paired_palette[f"{m} requested"] = c
        paired_palette[f"{m} used"] = _lighten(c)
    hue_order_paired = [
        f"{m} {v}" for m in sorted(machines) for v in ["requested", "used"]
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
                    .assign(variant="requested"),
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
        ax.set_xticklabels([_pipeline_label(p) for p in pipelines], rotation=20, ha="right")
        if log_scale:
            ax.set_yscale("log")
        if ax is not axes[0]:
            ax.get_legend().remove()
        else:
            ax.legend(
                title="Machine · type",
                fontsize=15,
                title_fontsize=16,
            )

    if title is not None:
        fig.suptitle(title)
    fig.tight_layout()

    if save:
        _save_fig(fig, "resource_requirements", save_dir, max_width_mm=170)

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


def _group_concurrent_replicates(run_df: pd.DataFrame) -> list[list[int]]:
    """Group a run's replicates into concurrent batches by start-time proximity."""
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
    save_dir: str = "out/figures",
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
                    bbox={
                        "boxstyle": "round,pad=0.15",
                        "facecolor": "white",
                        "edgecolor": "none",
                        "alpha": 0.75,
                    },
                )
        ax.set_xlabel("Normalized time", fontsize=18)
        ax.set_ylabel(ylabel or f"Concurrent {col}", fontsize=18)
        ax.set_title(_pipeline_label(pipeline), fontsize=19)
        ax.tick_params(axis="both", labelsize=17)
        if not shared_legend:
            # Mean labels are stacked in the upper-right corner; keep the legend
            # out of their way.
            ax.legend(
                title="Machine",
                loc="upper left" if annotate_means else "best",
                fontsize=17,
                title_fontsize=18,
            )

    stat_desc = (
        "mean ± range across replicates" if show_range else "mean across replicates"
    )
    fig.suptitle(
        f"Concurrent {col} over pipeline runtime ({stat_desc})", fontsize=20, y=1.08
    )
    if shared_legend:
        handles, labels = axes[0].get_legend_handles_labels()
        fig.legend(
            handles,
            labels,
            title="Machine",
            loc="upper center",
            bbox_to_anchor=(0.5, 0.0),
            ncol=len(machines),
            fontsize=17,
            title_fontsize=18,
        )
        fig.tight_layout(rect=(0, 0.08, 1, 1))
    else:
        fig.tight_layout()
    if save:
        _save_fig(fig, f"parallelism_timeline_{col}", save_dir, max_width_mm=170)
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
    save_dir: str = "out/figures",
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
                global_pow_max = max(
                    global_pow_max, max(np.max(p) for p in spline_profiles)
                )

        per_machine[m] = {
            "tdp": tdp,
            "color": color,
            "all_data": all_data,
            "global_cpu_max": global_cpu_max,
            "global_pow_max": global_pow_max,
        }

    n_rows = len(machines)
    n_cols = max((len(p) for p in pipelines_by_machine.values()), default=0)
    if n_cols == 0:
        return plt.figure()

    # Pass 2: plot with per-row (per-machine) shared scales
    fig, axes = plt.subplots(
        n_rows, n_cols, figsize=(5 * n_cols, 5 * n_rows), sharex=True, squeeze=False
    )

    cpu_label = (
        "CPUs used" if not show_power else "CPUs used / nf-co2footprint estimate [W]"
    )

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
                    fontsize=16,
                    color=color,
                    fontweight="bold",
                    va="center",
                )

            if show_power and spline_profiles:
                ax_pow.plot(
                    norm_t,
                    np.mean(spline_profiles, axis=0),
                    color=_PINK,
                    linewidth=1.5,
                    linestyle="-",
                    label="Turbostress spline (prop. idle) [W]",
                )

            ax_cpu.set_ylim(0, info["global_cpu_max"] * 1.1)
            if show_power:
                ax_pow.set_ylim(0, info["global_cpu_max"] * 1.1 * tdp)
                ax_pow.grid(False)

            ax_cpu.set_axisbelow(True)

            ax_cpu.set_title(_pipeline_label(pipeline), fontsize=19)
            ax_cpu.tick_params(axis="both", labelsize=17)
            if col == 0:
                ax_cpu.set_ylabel(
                    "Concurrent CPUs" if show_power else "Concurrent CPU usage [cores]",
                    fontsize=18,
                )
            else:
                ax_cpu.tick_params(axis="y", left=False, labelleft=False)
            if show_power:
                ax_pow.tick_params(axis="both", labelsize=17)
                if col == n_cols - 1:
                    ax_pow.set_ylabel("Estimated power [W]", fontsize=18)
                else:
                    ax_pow.tick_params(axis="y", right=False, labelright=False)
            if row == n_rows - 1:
                ax_cpu.set_xlabel("Normalized time", fontsize=18)

            if row == 0 and col == 0 and show_power:
                lines_cpu, labels_cpu = ax_cpu.get_legend_handles_labels()
                lines_pow, labels_pow = ax_pow.get_legend_handles_labels()
                shared_handles = lines_cpu + lines_pow
                shared_labels = labels_cpu + labels_pow

        row_label = (
            label if (n_rows == 1 and label is not None) else f"({chr(ord('a') + row)})"
        )
        _panel_label(axes[row][0], row_label, dy=1.08, fontsize=17)

    if title is not None:
        fig.suptitle(title, fontsize=20)
    if show_power:
        # Shared legend below the whole figure, not inset in the first panel --
        # an inset legend there collides with that panel's own data lines.
        fig.legend(
            shared_handles,
            shared_labels,
            loc="upper center",
            bbox_to_anchor=(0.5, 0.02),
            ncol=len(shared_labels),
            fontsize=17,
        )
        fig.tight_layout(rect=(0, 0.05, 1, 1))
    else:
        fig.tight_layout()

    if save:
        suffix = "_".join(machines)
        fname = (
            f"cpus_and_power_timeline_{suffix}"
            if show_power
            else f"cpu_usage_timeline_{suffix}"
        )
        _save_fig(fig, fname, save_dir, max_width_mm=170)
    return fig


def plot_task_cpu_distribution(
    raw_df: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    save: bool = False,
    save_dir: str = "out/figures",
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
                except Exception as e:
                    print(f"Skipping KDE fit for replicate: {e}")
                    continue

            if not rep_densities:
                continue

            mean_density = np.mean(rep_densities, axis=0)
            color = PIPELINE_PALETTE.get(pipeline, "#999999")
            ax.plot(
                x_grid,
                mean_density,
                label=_pipeline_label(pipeline),
                color=color,
                linewidth=1.8,
            )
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
        _save_fig(fig, "task_cpu_distribution", save_dir, max_width_mm=170)
    return fig


# ── Parallel scaling plots ────────────────────────────────────────────────────


_PARALLEL_RUN_PALETTE = {
    "standard": _BLUE,
    "parallel-2": _GREEN,
    "parallel-3": _ORANGE,
    "parallel-4": _VERMILLION,
    "taxprofiler-memory-optimized": _BLUE,
    "taxprofiler-memory-optimized-parallel-2": _GREEN,
    "taxprofiler-memory-optimized-parallel-3": _ORANGE,
    "taxprofiler-memory-optimized-parallel-4": _VERMILLION,
}


def _parallel_run_profiles(
    raw_df: pd.DataFrame,
    machine: str,
    pipeline: str,
    runs: list[str],
    cols: dict[str, str],
) -> dict[str, dict]:
    """
    For each run, group replicates into concurrent batches (by start-time
    proximity) and compute the mean/min/max concurrent-usage profile (over
    normalised time) for each column in `cols` ({profile_name: raw_df_col}).

    Returns {run: {"label": str, "color": str, profile_name: (mean, lo, hi)}}.
    """
    df = raw_df[
        (raw_df["machine"] == machine)
        & (raw_df["pipeline"] == pipeline)
        & (raw_df["run"].isin(runs))
    ].copy()

    out = {}
    for run in runs:
        rdf = df[df["run"] == run]
        if rdf.empty:
            continue
        groups = _group_concurrent_replicates(rdf)
        n_instances = len(groups[0])

        profiles = {name: [] for name in cols}
        for group in groups:
            tasks = rdf[rdf["replicate"].isin(group)]
            for name, col in cols.items():
                _, vals = _concurrent_profile(tasks, col=col)
                profiles[name].append(vals)

        out[run] = {
            "label": f"{n_instances} instance{'s' if n_instances > 1 else ''}",
            "color": _PARALLEL_RUN_PALETTE.get(run, "#999"),
            **{
                name: (np.mean(p, axis=0), np.min(p, axis=0), np.max(p, axis=0))
                for name, p in profiles.items()
            },
        }
    return out


def plot_parallel_cpu_timeline(
    raw_df: pd.DataFrame,
    machine: str = "ramses",
    pipeline: str = "taxprofiler",
    runs: list[str] | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    Two-panel shared-x plot: concurrent CPU usage (top, measured %cpu) and
    concurrent allocated cores (bottom), over normalised time, one line per
    concurrency level. Concurrent replicates are grouped by start-time
    proximity and tasks pooled so _concurrent_profile sums across all
    simultaneous instances. Shaded band = min-max across groups.
    """
    if runs is None:
        runs = ["standard", "parallel-2", "parallel-3"]

    df = raw_df.copy()
    df["cpu_cores"] = df["%cpu"] / 100
    profiles = _parallel_run_profiles(
        df, machine, pipeline, runs, {"used": "cpu_cores", "alloc": "cpus"}
    )

    fig, (ax_used, ax_alloc) = plt.subplots(
        2, 1, figsize=(7, 6), sharex=True, constrained_layout=True
    )

    for run in runs:
        p = profiles.get(run)
        if p is None:
            continue
        norm_t = np.linspace(0, 1, len(p["used"][0]))
        for ax, name in [(ax_used, "used"), (ax_alloc, "alloc")]:
            mean, lo, hi = p[name]
            ax.plot(norm_t, mean, color=p["color"], linewidth=2, label=p["label"])
            ax.fill_between(norm_t, lo, hi, color=p["color"], alpha=0.12)

    ax_used.set_ylabel("Concurrent CPU usage\n[cores]")
    ax_used.legend(title="Concurrent runs", loc="upper right")
    ax_alloc.set_ylabel("Concurrent requested\nCPUs [cores]")
    ax_alloc.set_xlabel("Normalized time")
    fig.suptitle(f"{_pipeline_label(pipeline)} on {machine.capitalize()} — concurrent CPU usage")

    if save:
        _save_fig(fig, f"parallel_cpu_timeline_{machine}", save_dir, max_width_mm=170)
    return fig


def plot_parallel_memory_timeline(
    raw_df: pd.DataFrame,
    machine: str = "ramses",
    pipeline: str = "taxprofiler",
    runs: list[str] | None = None,
    save: bool = False,
    save_dir: str = "out/figures",
) -> plt.Figure:
    """
    Two-panel shared-x plot: concurrent allocated memory [GB] (top) and
    concurrent peak RSS [GB] (bottom), over normalised time, one line per
    concurrency level. Same grouping/banding convention as
    plot_parallel_cpu_timeline.
    """
    if runs is None:
        runs = ["standard", "parallel-2", "parallel-3"]

    df = raw_df.copy()
    df["mem_gb"] = df["memory"] / 1e9
    df["rss_gb"] = df["peak_rss"] / 1e9
    profiles = _parallel_run_profiles(
        df, machine, pipeline, runs, {"mem": "mem_gb", "rss": "rss_gb"}
    )

    fig, (ax_mem, ax_rss) = plt.subplots(
        2, 1, figsize=(7, 6), sharex=True, constrained_layout=True
    )

    for run in runs:
        p = profiles.get(run)
        if p is None:
            continue
        norm_t = np.linspace(0, 1, len(p["mem"][0]))
        for ax, name in [(ax_mem, "mem"), (ax_rss, "rss")]:
            mean, lo, hi = p[name]
            ax.plot(norm_t, mean, color=p["color"], linewidth=2, label=p["label"])
            ax.fill_between(norm_t, lo, hi, color=p["color"], alpha=0.12)

    ax_mem.set_ylabel("Concurrent allocated\nmemory [GB]")
    ax_mem.legend(title="Concurrent runs", loc="upper right")
    ax_rss.set_ylabel("Concurrent peak\nRSS [GB]")
    ax_rss.set_xlabel("Normalized time")
    fig.suptitle(f"{_pipeline_label(pipeline)} on {machine.capitalize()} — concurrent memory usage")

    if save:
        _save_fig(fig, f"parallel_memory_timeline_{machine}", save_dir, max_width_mm=170)
    return fig


def plot_parallel_combined(
    energy_df: pd.DataFrame,
    machine: str = "ramses",
    pipeline: str = "taxprofiler",
    runs: list[str] | None = None,
    version: str | dict[str, str] = "4.1",
    idle_scale_col: str = "cpus_concurrent",
    save: bool = False,
    save_dir: str = "out/figures",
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

    `version` is either a single version string applied to all `runs`, or a
    per-run mapping (e.g. ``{"standard": "4.1", "parallel-2": "4.6"}``) for
    when the runs being compared come from different measurement versions.
    """
    if runs is None:
        runs = ["standard", "parallel-2", "parallel-3"]
    version_map = version if isinstance(version, dict) else {r: version for r in runs}

    fig, ax_err = plt.subplots(figsize=(8, 4))
    fig.subplots_adjust(right=0.72)

    df_e = energy_df[energy_df["run"].isin(runs)].copy()
    df_e["RAPL_total[Wh]"] = df_e["RAPL_workflow[Wh]"] + df_e["RAPL_baseline[Wh]"]
    df_e["err_cpu_rapl[%]"] = (
        100 * (df_e["Plugin_CPU[Wh]"] - df_e["RAPL_total[Wh]"]) / df_e["RAPL_total[Wh]"]
    )

    # Proportional idle: use the same idle_scale_col as the tables
    # (loaded from summary_execution_trace_runs.tsv, consistent with paper_tables.ipynb)
    total_cores = MACHINE_CORES[machine]
    scale_map = {}
    for run in runs:
        tsv = os.path.join(
            "out",
            "measurements",
            machine,
            version_map[run],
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
        ("err_cpu_rapl[%]", "Plugin CPU vs. RAPL-pkg-total", _BLUE, -0.10),
        ("err_cpu_rapl_prop[%]", "Plugin CPU vs. RAPL-pkg-prop", _PINK, 0.10),
    ]
    x_vals = sorted(df_e["num_parallel"].unique())
    x_map = {v: i for i, v in enumerate(x_vals)}
    rng = np.random.default_rng(42)

    # Blended transform: x in axes-fraction (for placing brackets right of the
    # plotted data), y in data coords (so brackets line up with each series).
    trans = blended_transform_factory(ax_err.transAxes, ax_err.transData)

    for i, (col, label, color, x_offset) in enumerate(series_e):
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

        # Bracket marking the total swing (max - min) of the mean error.
        y0, y1 = min(means), max(means)
        x0, cap = 1.06 + i * 0.16, 0.02
        ax_err.plot(
            [x0, x0 + cap, x0 + cap, x0],
            [y1, y1, y0, y0],
            transform=trans,
            color=color,
            linewidth=1.2,
            clip_on=False,
        )
        ax_err.text(
            x0 + cap + 0.015,
            (y0 + y1) / 2,
            f"{y1 - y0:.1f} pp",
            transform=trans,
            color=color,
            fontsize=9,
            fontweight="bold",
            va="center",
            ha="left",
            clip_on=False,
        )

    _zero_line(ax_err)
    ax_err.set_xticks(range(len(x_vals)))
    ax_err.set_xticklabels([str(v) for v in x_vals])
    ax_err.set_xlabel(f"Concurrent {_pipeline_label(pipeline)} instances")
    ax_err.set_ylabel("Signed error [%]")
    ax_err.legend(loc="lower right")

    if save:
        _save_fig(fig, save_name, save_dir, max_width_mm=170)
    return fig


def plot_parallel_model_comparison(
    series: list[tuple[pd.DataFrame, str, str, str]],
    machine: str = "ramses",
    pipeline: str = "taxprofiler",
    runs: list[str] | None = None,
    version: str | dict[str, str] = "4.1",
    idle_scale_col: str = "cpus_concurrent",
    save: bool = False,
    save_dir: str = "out/figures",
    save_name: str = "parallel_model_comparison",
) -> plt.Figure:
    """
    Plugin CPU estimation error vs. concurrent instances for several CPU
    power models at once, each compared against its own reference. Same
    style as plot_parallel_combined (scatter + errorbar + swing bracket),
    generalized to N series instead of a fixed TDP-vs-total/prop pair, and
    laid out like the other results figures (13-inch canvas, 16-19 pt fonts,
    header-style legend below the axes).

    `series` is a list of (energy_df, ref, label, color) tuples, where `ref`
    is "prop" (compare Plugin_CPU[Wh] against proportional-idle RAPL) or
    "total" (compare against raw RAPL-pkg-total). Each energy_df needs
    Plugin_CPU[Wh], RAPL_workflow[Wh], RAPL_baseline[Wh], run, and
    num_parallel columns (e.g. par_rapl_df with Plugin_CPU[Wh] swapped for a
    different model's estimate).

    `version` is either a single version string applied to all `runs`, or a
    per-run mapping (e.g. ``{"standard": "4.1", "parallel-2": "4.6"}``) for
    when the runs being compared come from different measurement versions.
    """
    if runs is None:
        runs = ["standard", "parallel-2", "parallel-3"]
    version_map = version if isinstance(version, dict) else {r: version for r in runs}

    # Style follows the other results figures: 13-inch canvas scaled to
    # 170 mm on save, 16-19 pt fonts, header-style legend below the axes.
    fig, ax_err = plt.subplots(figsize=(13, 7.0))
    fig.subplots_adjust(left=0.09, right=0.72, top=0.95, bottom=0.38)

    total_cores = MACHINE_CORES[machine]
    scale_map, usage_map = {}, {}
    for run in runs:
        tsv = os.path.join(
            "out",
            "measurements",
            machine,
            version_map[run],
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
        if "num_parallel" in tdf.columns and not tdf["num_parallel"].empty:
            usage_map[tdf["num_parallel"].iloc[0]] = tdf[
                "cpu_usage_concurrent[CPUs]"
            ].mean()

    x_vals, x_map = None, None
    rng = np.random.default_rng(42)
    trans = blended_transform_factory(ax_err.transAxes, ax_err.transData)
    n = len(series)
    offsets = np.linspace(-0.15, 0.15, n) if n > 1 else [0.0]

    for i, (energy_df, ref, label, color) in enumerate(series):
        df_e = energy_df[energy_df["run"].isin(runs)].copy()
        if ref == "prop":
            df_e["idle_scale"] = df_e["run"].map(scale_map)
            df_e["RAPL_ref[Wh]"] = (
                df_e["RAPL_workflow[Wh]"]
                + df_e["RAPL_baseline[Wh]"] * df_e["idle_scale"]
            )
        else:
            df_e["RAPL_ref[Wh]"] = df_e["RAPL_workflow[Wh]"] + df_e["RAPL_baseline[Wh]"]
        df_e["err[%]"] = (
            100 * (df_e["Plugin_CPU[Wh]"] - df_e["RAPL_ref[Wh]"]) / df_e["RAPL_ref[Wh]"]
        )
        df_e = df_e.sort_values("num_parallel")

        if x_vals is None:
            x_vals = sorted(df_e["num_parallel"].unique())
            x_map = {v: j for j, v in enumerate(x_vals)}

        x_offset = offsets[i]
        means = []
        for np_val in x_vals:
            sub = df_e[df_e["num_parallel"] == np_val]["err[%]"].dropna()
            xi = x_map[np_val]
            ax_err.scatter(
                xi + rng.uniform(-0.08, 0.08, len(sub)),
                sub,
                color=color,
                edgecolor="white",
                linewidth=0.6,
                s=50,
                alpha=0.6,
                zorder=3,
            )
            mean, std = sub.mean(), sub.std(ddof=1)
            ax_err.errorbar(
                xi + x_offset,
                mean,
                yerr=std,
                fmt="o",
                color=color,
                elinewidth=1.6,
                capsize=6,
                capthick=1.6,
                markersize=10,
                markeredgecolor="white",
                markeredgewidth=1.0,
                zorder=4,
            )
            means.append(mean)
        ax_err.plot(
            [x_map[v] + x_offset for v in x_vals],
            means,
            color=color,
            linewidth=1.8,
            label=label,
            zorder=2,
        )

        y0, y1 = min(means), max(means)
        # Lane spacing must clear cap + gap + the "XX.X pp" label's own
        # width, or one series' label overlaps the next series' bracket.
        x0, cap = 1.03 + i * 0.125, 0.015
        ax_err.plot(
            [x0, x0 + cap, x0 + cap, x0],
            [y1, y1, y0, y0],
            transform=trans,
            color=color,
            linewidth=1.6,
            clip_on=False,
        )
        ax_err.text(
            x0 + cap + 0.01,
            (y0 + y1) / 2,
            f"{y1 - y0:.0f} pp",
            transform=trans,
            color=color,
            fontsize=15,
            fontweight="bold",
            va="center",
            ha="left",
            clip_on=False,
        )

    _zero_line(ax_err)
    ax_err.set_xticks(range(len(x_vals)))
    # Label each tick with both N and the actually measured concurrent CPU
    # usage -- under static equal-core-split scheduling the two aren't the
    # same thing (usage doesn't scale monotonically with N; see the
    # concurrent resource usage plot), so this makes that visible on the
    # same axis instead of requiring a separate figure.
    ax_err.set_xticklabels(
        [
            f"{v}×\n({usage_map[v]:.1f} CPUs)" if v in usage_map else f"{v}×"
            for v in x_vals
        ],
        fontsize=16,
    )
    ax_err.set_xlabel(
        f"Concurrent {_pipeline_label(pipeline)} instances "
        "(mean concurrent CPU usage)",
        fontsize=18,
        labelpad=10,
    )
    ax_err.set_ylabel("CPU err. vs. reference [%]", fontsize=18)
    ax_err.tick_params(axis="y", labelsize=17)
    ax_err.tick_params(axis="x", length=0)

    handles, labels = ax_err.get_legend_handles_labels()
    header = "CPU estimate vs. reference"
    leg = fig.legend(
        handles=[_legend_header(header), *handles],
        labels=[header, *(f"  {lbl}" for lbl in labels)],
        loc="upper left",
        bbox_to_anchor=(0.09, 0.2),
        handlelength=1.8,
        fontsize=16,
        frameon=False,
    )
    _bold_headers(leg, {header})
    fig.text(
        0.6, 0.155,
        "Brackets: range of the mean error\nacross 1 to " + f"{len(x_vals)} instances",
        fontsize=15, color="0.3", va="top", ha="left",
    )

    if save:
        _save_fig(fig, save_name, save_dir, max_width_mm=170)
    return fig


def plot_calibration_comparison(
    cpu_data: pd.DataFrame,
    mem_data: pd.DataFrame,
    pipeline_order: list[str] = PIPELINE_ORDER,
    save: bool = False,
    save_dir: str = "out/figures",
    save_name: str = "calibration_comparison",
) -> plt.Figure:
    """
    Dumbbell plot: default vs. machine-specific calibrated error, one row per
    machine/pipeline, for CPU (TDP vs. linear fit, against RAPL-pkg-prop) and
    memory (default vs. machine-specific constant, against RAPL-ram-prop)
    side by side.

    cpu_data / mem_data: DataFrames with columns "Machine", "Pipeline", and
    exactly two more numeric columns (default error [%], calibrated error
    [%], in that order) -- e.g. from build_calibration_plot_data's numeric
    (unformatted) inputs.

    Both panels share one set of rows (the union of both inputs, grouped
    under a bold machine header row), so a machine/pipeline sits at the same
    height in both panels and is labelled once; rows a panel has no data for
    (e.g. memory on a machine without RAPL DRAM) are simply left empty.
    Styling (font sizes, header+items legend, panel labels) matches
    plot_estimation_accuracy_overview.
    """
    keys = pd.concat([cpu_data[["Machine", "Pipeline"]], mem_data[["Machine", "Pipeline"]]])
    keys["Machine"] = keys["Machine"].str.lower()
    machines = list(dict.fromkeys(keys["Machine"]))
    pipe_rank = {p: i for i, p in enumerate(pipeline_order)}

    # y position per (machine, pipeline); header rows get their own slot.
    row_y, tick_pos, tick_labels, header_ys = {}, [], [], []
    y = 0
    for m in machines:
        header_ys.append(y)
        tick_pos.append(y)
        tick_labels.append(m.capitalize())
        y += 1
        pipes = sorted(
            set(keys.loc[keys["Machine"] == m, "Pipeline"]),
            key=lambda p: pipe_rank.get(p, len(pipe_rank)),
        )
        for pipe in pipes:
            row_y[(m, pipe)] = y
            tick_pos.append(y)
            tick_labels.append(_pipeline_label(pipe))
            y += 1

    fig, (ax_cpu, ax_mem) = plt.subplots(
        1, 2, figsize=(13, 0.62 * y + 3.2), sharey=True
    )

    def _panel(ax, data, title, xlabel):
        default_col, calib_col = data.columns[2], data.columns[3]
        for _, row in data.iterrows():
            m = row["Machine"].lower()
            yy = row_y[(m, row["Pipeline"])]
            color = MACHINE_PALETTE.get(m.capitalize(), "#999999")
            d, c = row[default_col], row[calib_col]
            ax.plot([d, c], [yy, yy], color=color, linewidth=1.8, alpha=0.5, zorder=1)
            ax.scatter(
                [d], [yy], facecolors="white", edgecolors=color,
                linewidths=1.8, s=130, zorder=2,
            )
            ax.scatter(
                [c], [yy], facecolors=color, edgecolors="white",
                linewidths=0.8, s=150, zorder=3,
            )
        # Mark rows this panel has no data for, so the gap reads as "not
        # available" rather than a rendering glitch.
        present = {(r["Machine"].lower(), r["Pipeline"]) for _, r in data.iterrows()}
        for key, yy in row_y.items():
            if key not in present:
                ax.text(
                    0.5, yy, "n/a", transform=ax.get_yaxis_transform(),
                    ha="center", va="center", fontsize=15, color="0.55", style="italic",
                )
        # Line widths here are chosen so that, after _save_fig's scale-down to
        # 170 mm (~0.54x), every stroke stays within GigaScience's 0.25-1 pt.
        _zero_line(ax, vertical=True)
        for hy in header_ys[1:]:
            ax.axhline(hy - 0.5, color="0.85", linewidth=0.8, zorder=0)
        ax.grid(axis="y", visible=False)
        ax.set_xlabel(xlabel, fontsize=18)
        ax.set_title(title, fontsize=19)
        ax.tick_params(axis="both", labelsize=17)
        ax.tick_params(axis="y", length=0)
        # Breathing room so markers at the extremes aren't clipped by spines.
        lo, hi = ax.get_xlim()
        pad = 0.06 * (hi - lo)
        ax.set_xlim(lo - pad, hi + pad)

    _panel(ax_cpu, cpu_data, "CPU", "Error vs. RAPL-pkg-prop [%]")
    _panel(ax_mem, mem_data, "Memory", "Error vs. RAPL-ram-prop [%]")

    ax_cpu.set_yticks(tick_pos)
    ax_cpu.set_yticklabels(tick_labels)
    for text in ax_cpu.get_yticklabels():
        if text.get_text() in {m.capitalize() for m in machines}:
            text.set_fontweight("bold")
    ax_cpu.set_ylim(y - 0.5, -0.6)

    _panel_label(ax_cpu, "(a)", fontsize=19, dx=0, dy=1.02)
    _panel_label(ax_mem, "(b)", fontsize=19, dx=0, dy=1.02)

    # Header+items legend in the same style as plot_estimation_accuracy_overview:
    # "Estimate" (header + 2) and "Machine" (header + 2) as two columns.
    _H = lambda lbl: mpatches.Patch(facecolor="none", edgecolor="none", label=lbl)  # noqa: E731
    estimate_handles = [
        Line2D(
            [0], [0], marker="o", linestyle="none", markersize=11,
            markerfacecolor="white", markeredgecolor="0.3", markeredgewidth=1.8,
            label="  default (TDP / default const.)",
        ),
        Line2D(
            [0], [0], marker="o", linestyle="none", markersize=11,
            markerfacecolor="0.3", markeredgecolor="white",
            label="  calibrated (linear fit / machine const.)",
        ),
    ]
    machine_handles = [
        Line2D(
            [0], [0], marker="o", linestyle="none", markersize=11,
            markerfacecolor=MACHINE_PALETTE[m.capitalize()], markeredgecolor="white",
            label=f"  {m.capitalize()}",
        )
        for m in machines
        if m.capitalize() in MACHINE_PALETTE
    ]
    headers = {"Estimate", "Machine"}

    # Not tight_layout(): it doesn't know about the figure-level legend hung
    # below the axes. Explicit margins instead, reserving bottom space for it.
    fig_h = fig.get_figheight()
    fig.subplots_adjust(
        left=0.2, right=0.98, top=1 - 0.8 / fig_h, bottom=2.0 / fig_h, wspace=0.08
    )
    leg = fig.legend(
        handles=[_H("Estimate"), *estimate_handles, _H("Machine"), *machine_handles],
        loc="upper center",
        bbox_to_anchor=(0.5 * (ax_cpu.get_position().x0 + ax_mem.get_position().x1), 1.15 / fig_h),
        ncol=2,
        columnspacing=2.0,
        handlelength=1.2,
        fontsize=16,
        frameon=False,
    )
    for text in leg.get_texts():
        if text.get_text() in headers:
            text.set_fontweight("bold")
            text.set_fontsize(17)

    if save:
        _save_fig(fig, save_name, save_dir, max_width_mm=170)

    return fig


# ── CPU usage vs. estimation error (all runs) ─────────────────────────────────


def load_cpu_usage_vs_error_data(
    specs: list[tuple[str, str, str, str]],
    base_dir: Path | None = None,
    linear_filename: str | None = "summary_plugin_post_run_linear_fit_runs.tsv",
) -> pd.DataFrame:
    """
    Per-replicate TDP CPU-energy error vs. RAPL-pkg-prop, paired with that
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

    # Dense grid, no blank filler cells: split RAPL into "pkg"/"ram" columns
    # when both exist so every column has exactly one header + two items
    # (active on top, idle/memory below).
    rapl = METHOD_COLOR["RAPL"]
    if has_rapl_mem:
        columns = [
            (
                "RAPL pkg",
                [
                    _patch(rapl, a(1.00), "  workflow"),
                    _patch(rapl, a(0.30), "  idle (pkg_prop)"),
                ],
            ),
            (
                "RAPL ram",
                [
                    _patch(rapl, a(1.00), "  workflow", hatch="////"),
                    _patch(rapl, a(0.30), "  idle (ram_prop)", hatch="////"),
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
    # Two legend columns, each stacking two header+items groups (RAPL pkg/ram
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


def plot_cpu_usage_vs_error(
    data: pd.DataFrame,
    save: bool = False,
    save_dir: str = "out/figures",
    save_name: str = "cpu_usage_vs_error",
) -> plt.Figure:
    """
    Measured concurrent CPU utilization (x, % of that machine's logical cores
    -- puts Ramses and Firefly on the same 0-100% scale) vs. CPU-energy error
    against RAPL-pkg-prop (y), for the plugin's default TDP model and its
    linear-fit CPU power model (see load_cpu_usage_vs_error_data).

    One vertical pair per (machine, version, run, pipeline), each the mean
    over that run's replicates: hollow marker = TDP, filled marker = linear
    fit (same hollow-default / filled-calibrated convention as
    plot_calibration_comparison). The pair is vertical because a run's
    utilization is the same under both models. Color = machine, marker =
    pipeline (PIPELINE_MARKERS). Additionally:

    - "N×" labels mark the parallel-N runs;
    - the gray lines are least-squares fits through each model's run means
      (dashed = TDP, solid = linear fit);
    - the legend gives each model's MAPE per machine: mean absolute
      per-repeat error of each pipeline (repeats pooled across its runs),
      averaged over the machine's pipelines.

    Runs without a linear-fit recomputation get a TDP marker only. Styling
    (font sizes, header+items legend) matches
    plot_estimation_accuracy_overview.
    """
    keys = ["machine", "version", "run", "pipeline"]
    has_memory_optimized = bool(data["run"].str.contains("memory-optimized").any())
    fig, ax = plt.subplots(figsize=(13, 6.6))
    _draw_paired_errors(
        ax,
        _run_means(data, "cpu_utilization_pct"),
        "TDP",
        "Linear fit",
        trends=("TDP trend", "linear-fit trend"),
        mark_memory_optimized=has_memory_optimized,
    )
    ax.set_xlabel("CPU utilization [%]", fontsize=18)
    ax.set_ylabel("CPU err. vs. RAPL-pkg-prop [%]", fontsize=18)

    # MAPE as defined in the paper: mean |PE| over all repeats of a pipeline on
    # a machine (pooled across its runs), then averaged over that machine's
    # pipelines -- one value per machine and model, no average over machines.
    mape = (
        data.assign(abs_err=data["err_pct"].abs())
        .groupby(["model", "machine", "pipeline"])["abs_err"]
        .mean()
        .groupby(["model", "machine"])
        .mean()
    )

    def _mape_label(name, model):
        per_machine = ", ".join(
            f"{m.capitalize()} {v:.0f}%" for m, v in mape[model].items()
        )
        return f"  {name}, MAPE\n  {per_machine}"

    model_handles = [
        _legend_marker(
            marker="o", markerfacecolor="white", markeredgecolor="0.3",
            markeredgewidth=1.8, label=_mape_label("TDP (default)", "TDP"),
        ),
    ]
    if "Linear fit" in mape.index.get_level_values("model"):
        model_handles.append(
            _legend_marker(
                marker="o", markerfacecolor="0.3", markeredgecolor="white",
                label=_mape_label("linear fit", "Linear fit"),
            )
        )
    pipeline_handles, machine_handles = _pipeline_and_machine_handles(
        data["pipeline"].unique()
    )
    memory_handles = (
        [
            _legend_header("Memory"),
            _legend_marker(
                marker="o", markerfacecolor="none", markeredgecolor="0.25",
                markeredgewidth=1.0, markersize=17, label="  optimized",
            ),
        ]
        if has_memory_optimized
        else []
    )

    # Not tight_layout(): it doesn't know about the figure-level legend to
    # the right of the axes. Explicit margins instead, reserving space for it.
    fig.subplots_adjust(left=0.09, right=0.62, bottom=0.14, top=0.95)
    leg = fig.legend(
        handles=[
            _legend_header("Model"), *model_handles,
            _legend_header("Pipeline"), *pipeline_handles,
            _legend_header("Machine"), *machine_handles,
            *memory_handles,
        ],
        loc="center left",
        bbox_to_anchor=(0.64, 0.545),
        handlelength=1.2,
        fontsize=16,
        frameon=False,
    )
    _bold_headers(leg, {"Model", "Pipeline", "Machine", "Memory"})

    if save:
        _save_fig(fig, save_name, save_dir, max_width_mm=170)
    return fig


# ── Combined estimation-accuracy overview (panels a + b) ──────────────────────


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
    CPU + memory) for a single machine -- same convention as
    plot_energy_components_proportional, just one machine's panel instead of
    the full multi-machine grid; (b) measured CPU utilization vs. TDP
    CPU-energy error against RAPL-pkg-prop, one point per run (mean over its
    repeats; see load_cpu_usage_vs_error_data), with a least-squares TDP
    trend line through the run means.

    Font sizes here are intentionally large (matching plot_energy_components'
    convention): _save_fig's max_width_mm=170 (the GigaScience double-column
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
    # TDP rows only -- the linear-fit comparison lives in plot_cpu_usage_vs_error.
    # One point per run (mean over its repeats), as in plot_cpu_usage_vs_error.
    run_means = (
        cpu_usage_vs_error_data[cpu_usage_vs_error_data["model"] == "TDP"]
        .groupby(["machine", "version", "run", "pipeline"])[
            ["cpu_utilization_pct", "err_pct"]
        ]
        .mean()
        .reset_index()
    )
    for (m, pipeline), sub in run_means.groupby(["machine", "pipeline"]):
        ax_b.scatter(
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
        ax_b, run_means["cpu_utilization_pct"], run_means["err_pct"], "TDP trend"
    )
    _zero_line(ax_b)
    ax_b.set_xlabel("CPU utilization [%]", fontsize=18)
    ax_b.set_ylabel("CPU err. vs. RAPL-pkg-prop [%]", fontsize=18)
    ax_b.tick_params(axis="both", labelsize=17)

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
        if pipeline in cpu_usage_vs_error_data["pipeline"].unique()
    ]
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

    (a) CPU: error vs. RAPL-pkg-prop against CPU utilization, TDP -> linear
        fit, all runs in `cpu_usage_vs_error_data`.
    (b) Memory: error vs. RAPL-ram-prop against requested memory (mean
        requested concurrent memory / machine memory, the scale behind
        RAPL-ram-prop), default 0.3725 W/GB -> machine-specific constant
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
        # plot_power_model_curves).
        trends=False,
        emphasize_default=True,
        label_parallel=False,
    )
    ax_a.set_title("CPU", fontsize=19)
    ax_a.set_xlabel("CPU utilization [%]", fontsize=18)
    ax_a.set_ylabel("CPU err. vs. RAPL-pkg-prop [%]", fontsize=18)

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
    ax_b.set_ylabel("Mem. err. vs. RAPL-ram-prop [%]", fontsize=18)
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


# ── Parallel runs: dynamic/idle breakdown of the linear-fit estimate ──────────


def plot_parallel_energy_breakdown(
    data: pd.DataFrame,
    title: str = "Ramses, nf-core/taxprofiler",
    save: bool = False,
    save_dir: str = "out/figures",
    save_name: str = "parallel_energy_breakdown",
) -> plt.Figure:
    """
    CPU energy of 1-4 concurrent instances: RAPL-pkg-prop (active + the
    allocated-cores share of idle) next to the linear-fit plugin estimate
    (dynamic + idle), each bar the mean over the replicates, dots = each
    replicate's total. Above the plugin bar: its mean percentage error vs.
    RAPL-pkg-prop (MPE). `data` from paper_tables.load_linear_parallel_breakdown;
    energies are per batch of N instances.
    """
    ALPHA_SCALE = 0.95
    a = lambda x: x * ALPHA_SCALE  # noqa: E731
    instances = sorted(data["instances"].unique())

    fig, ax = plt.subplots(figsize=(13, 6.6))
    bar_groups = [
        {
            "label": "RAPL",
            "color": METHOD_COLOR["RAPL"],
            "segments": [
                ("rapl_workflow[Wh]", a(1.00), None),
                ("rapl_idle_prop[Wh]", a(0.30), None),
            ],
        },
        {
            "label": "nf-co2footprint (linear fit)",
            "color": _ORANGE,
            "segments": [
                ("plugin_dynamic[Wh]", a(1.00), None),
                ("plugin_idle[Wh]", a(0.30), None),
            ],
        },
    ]
    x = _draw_stacked_bars(ax, data, "instances", instances, bar_groups)

    # Plugin bar offset within each group, as computed in _draw_stacked_bars.
    group_w = 0.72
    plugin_x = x + group_w / 4
    err = 100 * (data["energy_consumption CPU[Wh]"] - data["rapl_prop[Wh]"]) / data[
        "rapl_prop[Wh]"
    ]
    mpe = err.groupby(data["instances"]).mean()
    top = data.groupby("instances")["energy_consumption CPU[Wh]"].max()
    for xi, n in zip(plugin_x, instances):
        ax.annotate(
            f"{mpe[n]:+.0f}%", xy=(xi, top[n]), xytext=(0, 10),
            textcoords="offset points", ha="center", va="bottom",
            fontsize=15, color="0.25",
        )

    ax.set_xticks(x)
    ax.set_xticklabels([f"{n}×" for n in instances], fontsize=17)
    ax.set_xlabel("Concurrent instances", fontsize=18)
    ax.set_ylabel("CPU energy [Wh]", fontsize=18)
    ax.tick_params(axis="y", labelsize=17)
    ax.tick_params(axis="x", length=0)
    ax.margins(y=0.1)
    ax.set_title(title, fontsize=19)

    def _patch(fc, alpha, lbl):
        return mpatches.Patch(facecolor=fc, alpha=alpha, label=lbl)

    plugin_header = "nf-co2footprint\n(linear fit)"
    handles = [
        _legend_header("RAPL pkg"),
        _patch(METHOD_COLOR["RAPL"], a(1.00), "  workflow"),
        _patch(METHOD_COLOR["RAPL"], a(0.30), "  idle (pkg_prop)"),
        _legend_header(plugin_header),
        _patch(_ORANGE, a(1.00), "  dynamic"),
        _patch(_ORANGE, a(0.30), "  idle"),
        Line2D(
            [0], [0], marker="o", linestyle="none", markersize=6,
            markerfacecolor="0.15", markeredgecolor="none",
            label="  replicate total",
        ),
    ]
    # Not tight_layout(): it doesn't know about the figure-level legend to
    # the right of the axes. Explicit margins instead, reserving space for it.
    fig.subplots_adjust(left=0.09, right=0.68, bottom=0.14, top=0.92)
    leg = fig.legend(
        handles=handles,
        loc="center left",
        bbox_to_anchor=(0.70, 0.58),
        handlelength=1.2,
        fontsize=16,
        frameon=False,
    )
    _bold_headers(leg, {"RAPL pkg", plugin_header})
    fig.text(
        0.70 + 0.012, 0.22, "+x%: plugin error vs.\nRAPL-pkg-prop (MPE)",
        fontsize=15, color="0.25", va="top",
    )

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
        active/dynamic (solid) and idle (light): RAPL-pkg-prop next to
        nf-co2footprint's linear-fit estimate (idle charged per reserved
        core), and RAPL-pkg-total next to Ichnos+ (full idle). Same numbers
        as plot_model_comparison_bars (_compute_single_run_model_data); the
        label above each estimate is its error vs. its reference.
    (b) CPU error vs. number of concurrent instances (`parallel_errors` from
        paper_tables.load_parallel_errors): nf-co2footprint's linear fit vs.
        RAPL-pkg-prop, replicates as dots, mean ± SD. Ichnos+ (vs.
        RAPL-pkg-total) assumes exclusive use of the machine: its single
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
        ("RAPL-pkg-\nprop", gray, row["rapl_workflow"], row["rapl_idle_alloc"], None),
        (
            "nf-co2-\nfootprint",
            _ORANGE,
            row["linear_dynamic_Wh"],
            row["linear_idle_alloc_Wh"],
            row["rapl_workflow"] + row["rapl_idle_alloc"],
        ),
        ("RAPL-pkg-\ntotal", gray, row["rapl_workflow"], row["rapl_idle_full"], None),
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
                       label="  nf-co2footprint (linear fit) vs. RAPL-pkg-prop"),
                Line2D([0], [0], color=ichnos_color, linestyle="none", marker="o",
                       markersize=9, markeredgecolor="white",
                       label="  Ichnos+ (linear) vs. RAPL-pkg-total, single instance"),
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
