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

RUN_ORDER = ["standard", "parallel-2", "parallel-3"]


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
    pipeline_markers: dict[str, str] | None = None,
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
    if pipeline_markers is None:
        pipeline_markers = PIPELINE_MARKERS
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

        # ── scatter: each trial coloured by reference and marked by pipeline ──
        pipelines_in_data = sorted(data["pipeline"].unique())
        references_in_data = sorted(data["reference"].unique())
        for pipe, reference in product(pipelines_in_data, references_in_data):
            pipe_data = data[(data["pipeline"] == pipe) & (data["reference"] == reference)]
            if pipe_data.empty:
                continue
            x_base = np.array([list(run_order).index(r) for r in pipe_data["run"]])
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
            for run in run_order:
                sub = ref_data[ref_data["run"] == run]
                if sub.empty:
                    continue
                mean = sub["pe"].mean() * 100
                std = sub["pe"].std(ddof=1) * 100

                # Shifts the bars to the left
                x_pos = list(run_order).index(run) - 0.22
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
        ax.set_title(f"Method: {method}")
        ax.set_xlabel("Run configuration")
        ax.set_ylabel("Percentage error [%]")
        ax.set_xticks(range(len(run_order)))
        ax.set_xticklabels(run_order)
        
        # ── dual-section legend ──
        # Pipeline markers
        pipe_patches = [
            Line2D([0], [0], color="#ffffff", markerfacecolor="#333333", marker=pipeline_markers.get(pipeline, "O"), label=pipeline)
            for pipeline in pipelines_in_data
        ]
        leg1 = ax.legend(
            handles=pipe_patches, title="Pipeline",
            frameon=True, loc="upper left", bbox_to_anchor=(0.2, 1),
        )
        ax.add_artist(leg1)
        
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


def faceted_scatter_plot(
    data : pd.DataFrame,
    estimation_label: str = "Plugin[Wh]",
    measured_label: str = "Wattmeter[Wh]",
    machine_colors: dict[str, str] = MACHINE_PALETTE,
    machines: list[str]|None = None,
    save: bool = False,
    save_dir = "out/plots",
) -> plt.Figure:
    """
    Make a faceted scatter plot to assess correlation between estimation and measurement.
    """
    if machines is None:
        machines = data["machine"].unique().tolist()

    # Make a grid depending on the pipelines 
    grid = sns.FacetGrid(data, col="pipeline", height=4, sharex=False, sharey=False)
    # Set axes lables
    grid.set_axis_labels("Measured energy (Wh)", "Estimated energy (Wh)")
    # Set title with pipeline run and mean energy consumption
    grid.set_titles("{col_name}")

    # Calaculate and insert R² and MAPE for each facet
    for ax, pipeline in zip(grid.axes.flat, data['pipeline'].unique()):
        
        # Extract pipeline data
        pipeline_df = data[data['pipeline'] == pipeline]

        # Extract estimated and measured values for the current pipeline
        x_estimated =  pipeline_df[estimation_label].values
        y_measured = pipeline_df[measured_label].values

        ax.set_title(f"{pipeline} (≈{y_measured.mean():.0f} Wh)")

        # Calculate error values
        r_squared = np.corrcoef(x_estimated, y_measured)[0, 1] ** 2
        mape = np.mean(np.abs((y_measured - x_estimated) / y_measured)) * 100

        # Add background color for text box
        ax.text(0.05, 0.95, f"$R^2$: {r_squared:.2f}\nMAPE: {mape:.2f}%", transform=ax.transAxes, verticalalignment='top', bbox=dict(boxstyle="round,pad=0.5", facecolor="white", alpha=0.5))
        
        # Add mean point for each machine
        for machine in machines:
            machine_df = pipeline_df[pipeline_df["machine"] == machine]
            x_mean = np.mean(machine_df[estimation_label])
            y_mean = np.mean(machine_df[measured_label])
            
            # Scatter plot of all values
            ax.scatter(machine_df[estimation_label], machine_df[measured_label], marker=".", color=machine_colors[machine], label=machine)
            # Use scatter to plot the mean point with a distinct marker and color and a bigger size
            ax.scatter(x_mean, y_mean, marker="1", color="black", s=100, alpha=0.75, label=f'{machine} (mean)')
        
        # Add diagonal line to each facet
        ax.plot(ax.get_xlim(), ax.get_ylim(), ls="--", color="grey", alpha=0.5, label="Perfect estimation (1:1)")

    plt.legend(title="Legend", loc='lower right')
    fig = grid.figure

    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(
            os.path.join(save_dir, f"faceted_scatter_{ts}.png"),
            dpi=300, bbox_inches="tight",
        )
    
    return fig