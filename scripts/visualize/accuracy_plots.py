import os
from datetime import datetime

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.patches import Patch

rc_params = {
    "font.size": 12,
    "axes.titlesize": 14,
    "axes.labelsize": 12,
    "axes.titleweight": "bold",
}
sns.set_theme(palette="Set2", color_codes=True, rc=rc_params)

METHOD_PALETTE = {
    "Wattmeter": "#66c2a5",
    "RAPL": "#fc8d62",
    "Plugin": "#8da0cb",
    "Ichnos": "#e78ac3",
}

REF_PALETTE = {
    "RAPL": "#fc8d62",
    "Wattmeter": "#66c2a5",
}

PIPELINE_PALETTE = {
    "detaxizer": "#e7298a",
    "taxprofiler": "#7570b3",
    "rnaseq": "#d95f02",
    "demo": "#1b9e77",
}

RUN_ORDER = ["standard", "parallel-3", "parallel-2", "heavy"]


def _melt_for_plot(merged: pd.DataFrame) -> pd.DataFrame:
    """Convert wide merged DataFrame to long format for seaborn."""
    id_vars = ["run", "pipeline", "trial_index"]
    value_vars = [f"{m}[Wh]" for m in ["Wattmeter", "RAPL", "Plugin", "Ichnos"]]
    long = merged.melt(id_vars=id_vars, value_vars=value_vars,
                       var_name="method", value_name="energy_Wh")
    long["method"] = long["method"].str.replace(r"\[Wh\]$", "", regex=True)
    return long


def plot_percentage_errors(
    error_df: pd.DataFrame,
    run_order: list[str] | None = None,
    pipeline_palette: dict[str, str] | None = None,
    save: bool = False,
    save_dir: str = "out/plots",
) -> plt.Figure:
    """
    Percentage-error dot plot, faceted by estimation method.

    One panel per method; x = run; y = % error.
    Individual trials are coloured by **pipeline** (first legend section).
    Mean ± SD markers use colours from *REF_PALETTE* for RAPL / Wattmeter
    (second legend section).

    A horizontal line at 0 % is drawn for reference.
    """
    if run_order is None:
        run_order = RUN_ORDER
    if pipeline_palette is None:
        pipeline_palette = PIPELINE_PALETTE

    plot_df = error_df[error_df["reference"].isin(["RAPL", "Wattmeter"])].copy()
    plot_df = plot_df[plot_df["run"].isin(run_order)]
    plot_df["run"] = pd.Categorical(plot_df["run"], categories=run_order, ordered=True)

    methods = plot_df["method"].unique()
    fig, axes = plt.subplots(
        nrows=1, ncols=len(methods),
        figsize=(7 * len(methods), 5),
        sharey=False, squeeze=False,
    )
    axes = axes[0]

    for ax, method in zip(axes, methods):
        data = plot_df[plot_df["method"] == method]

        # ── scatter: each trial coloured by pipeline ──
        pipelines_in_data = sorted(data["pipeline"].unique())
        for pipe in pipelines_in_data:
            pipe_data = data[data["pipeline"] == pipe]
            if pipe_data.empty:
                continue
            x_base = np.array([list(run_order).index(r) for r in pipe_data["run"]])
            jitter = np.random.default_rng(42).uniform(-0.18, 0.18, len(pipe_data))
            x_pos = x_base + jitter
            colour = pipeline_palette.get(pipe, "#333333")
            ax.scatter(
                x_pos, pipe_data["pe"] * 100,
                color=colour, edgecolor="black",
                linewidth=0.3, s=25, alpha=0.55, label=pipe, zorder=3,
            )

        # ── mean ± SD markers, coloured by reference ──
        for ref in ["RAPL", "Wattmeter"]:
            ref_data = data[data["reference"] == ref]
            if ref_data.empty:
                continue
            for ri in run_order:
                sub = ref_data[ref_data["run"] == ri]
                if sub.empty:
                    continue
                mean = sub["pe"].mean() * 100
                std = sub["pe"].std(ddof=1) * 100
                xi = list(run_order).index(ri) + (0.22 if ref == "RAPL" else -0.22)
                ax.errorbar(
                    xi, mean, yerr=std, fmt="o",
                    color=REF_PALETTE[ref], capsize=4, capthick=1.5,
                    markersize=9, markeredgecolor="black", markeredgewidth=0.5,
                    zorder=4,
                )

        ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
        ax.set_title(f"Method: {method}")
        ax.set_xlabel("Run configuration")
        ax.set_ylabel("Percentage error [%]")
        ax.set_xticks(range(len(run_order)))
        ax.set_xticklabels(run_order)

        # ── dual-section legend ──
        pipe_patches = [
            Patch(color=pipeline_palette.get(p, "#333"), label=p)
            for p in pipelines_in_data
        ]
        ref_patches = [
            Patch(color=REF_PALETTE[r], label=r) for r in ["RAPL", "Wattmeter"]
        ]

        leg1 = ax.legend(
            handles=pipe_patches, title="Pipeline",
            frameon=True, loc="upper left", bbox_to_anchor=(0, 1),
        )
        ax.add_artist(leg1)
        ax.legend(
            handles=ref_patches, title="Reference",
            frameon=True, loc="upper left",
            bbox_to_anchor=(0, 0.85),
        )

    fig.suptitle(
        "Estimation error relative to RAPL (lower bound) and Wattmeter (upper bound)",
        fontweight="bold",
    )
    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(
            os.path.join(save_dir, f"percentage_errors_{ts}.png"),
            dpi=300, bbox_inches="tight",
        )

    return fig
