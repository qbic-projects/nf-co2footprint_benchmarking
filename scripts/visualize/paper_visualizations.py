import os
from datetime import datetime
from itertools import product

from matplotlib.lines import Line2D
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
    "RAPL": "#e7298a",
    "Wattmeter": "#668ec2",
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
    "demo": "*"
}

MACHINE_PALETTE = {
    "Ramses": "#668ec2",
    "Firefly": "#e7298a"
}


def _melt_for_plot(merged: pd.DataFrame) -> pd.DataFrame:
    """Convert wide merged DataFrame to long format for seaborn."""
    id_vars = ["run", "pipeline", "trial_index"]
    value_vars = [f"{m}[Wh]" for m in ["Wattmeter", "RAPL", "Plugin", "Ichnos"]]
    long = merged.melt(id_vars=id_vars, value_vars=value_vars,
                       var_name="method", value_name="energy_Wh")
    long["method"] = long["method"].str.replace(r"\[Wh\]$", "", regex=True)
    return long

def plot_parallel_percentage_errors(
    error_df: pd.DataFrame,
    runs: list[str] = ["standard", "parallel-2", "parallel"],
    pipeline_palette: dict[str, str] = PIPELINE_PALETTE,
    pipeline_markers: dict[str, str] = PIPELINE_MARKERS,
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

        # ── scatter: each trial coloured by reference and marked by pipeline ──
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
                x_pos, pipe_data["pe"] * 100,
                color=color, marker=marker, edgecolor="black",
                linewidth=0.3, s=25, alpha=0.55, label=pipe, zorder=3,
            )

        # ── mean ± SD markers, coloured by reference ──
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
                mean = sub["pe"].mean() * 100
                std = sub["pe"].std(ddof=1) * 100

                # Shifts the bars to the left
                x_pos = list(runs).index(run) - 0.22
                mapes.append(mean)
                x_positions.append(x_pos)

                ax.errorbar(
                    x_pos, mean, yerr=std, fmt=".",
                    color=REF_PALETTE[ref], capsize=4, capthick=1.5,
                    markersize=8, markeredgecolor="black", markeredgewidth=0.5,
                    zorder=4,
                )
            # Make lineplot
            ax.plot(x_positions, mapes, color=REF_PALETTE[ref])

        ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
        ax.set_xlabel("Number of parallel runs")
        ax.set_ylabel("Percentage error [%]")
        ax.set_xticks(range(len(runs)))
        ax.set_xticklabels([plot_df[plot_df["run"] == run]["num_parallel"].values[0] for run in runs])
        
        # ── dual-section legend ──
        # Pipeline markers
        if len(pipelines_in_data) > 1:
            pipe_patches = [
                Line2D([0], [0], color="#ffffff", markerfacecolor="#333333", marker=pipeline_markers.get(pipeline, "O"), label=pipeline)
                for pipeline in pipelines_in_data
            ]
            pipeline_legend = ax.legend(
                handles=pipe_patches, title="Pipeline",
                frameon=True, loc="upper left", bbox_to_anchor=(0.2, 1),
            )
            ax.add_artist(pipeline_legend)
        
        # Reference palette
        ref_patches = [
            Patch(color=REF_PALETTE[r], label=r)
            for r in references_in_data
        ]
        leg2 = ax.legend(
            handles=ref_patches, title="Reference",
            frameon=True, loc="upper left",
            bbox_to_anchor=(0, 1),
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


def plot_parallel_percentage_errors(
    error_df: pd.DataFrame,
    runs: list[str] = ["standard", "parallel-2", "parallel"],
    pipeline_palette: dict[str, str] = PIPELINE_PALETTE,
    pipeline_markers: dict[str, str] = PIPELINE_MARKERS,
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

        # ── scatter: each trial coloured by reference and marked by pipeline ──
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
                x_pos, pipe_data["pe"] * 100,
                color=color, marker=marker, edgecolor="black",
                linewidth=0.3, s=25, alpha=0.55, label=pipe, zorder=3,
            )

        # ── mean ± SD markers, coloured by reference ──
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
                mean = sub["pe"].mean() * 100
                std = sub["pe"].std(ddof=1) * 100

                # Shifts the bars to the left
                x_pos = list(runs).index(run) - 0.22
                mapes.append(mean)
                x_positions.append(x_pos)

                ax.errorbar(
                    x_pos, mean, yerr=std, fmt=".",
                    color=REF_PALETTE[ref], capsize=4, capthick=1.5,
                    markersize=8, markeredgecolor="black", markeredgewidth=0.5,
                    zorder=4,
                )
            # Make lineplot
            ax.plot(x_positions, mapes, color=REF_PALETTE[ref])

        ax.axhline(0, color="gray", linestyle="--", linewidth=0.8)
        ax.set_xlabel("Number of parallel runs")
        ax.set_ylabel("Percentage error [%]")
        ax.set_xticks(range(len(runs)))
        ax.set_xticklabels([plot_df[plot_df["run"] == run]["num_parallel"].values[0] for run in runs])
        
        # ── dual-section legend ──
        # Pipeline markers
        if len(pipelines_in_data) > 1:
            pipe_patches = [
                Line2D([0], [0], color="#ffffff", markerfacecolor="#333333", marker=pipeline_markers.get(pipeline, "O"), label=pipeline)
                for pipeline in pipelines_in_data
            ]
            pipeline_legend = ax.legend(
                handles=pipe_patches, title="Pipeline",
                frameon=True, loc="upper left", bbox_to_anchor=(0.2, 1),
            )
            ax.add_artist(pipeline_legend)
        
        # Reference palette
        ref_patches = [
            Patch(color=REF_PALETTE[r], label=r)
            for r in references_in_data
        ]
        leg2 = ax.legend(
            handles=ref_patches, title="Reference",
            frameon=True, loc="upper left",
            bbox_to_anchor=(0, 1),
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