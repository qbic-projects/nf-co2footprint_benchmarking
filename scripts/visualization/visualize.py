import os
from datetime import datetime
from os.path import join

import matplotlib
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.axes import Axes
from matplotlib.legend_handler import HandlerTuple
from matplotlib.patches import Circle, Rectangle, RegularPolygon
from matplotlib.path import Path
from matplotlib.projections import register_projection
from matplotlib.projections.polar import PolarAxes
from matplotlib.spines import Spine
from matplotlib.transforms import Affine2D
from mpl_toolkits.axes_grid1.inset_locator import inset_axes, mark_inset
from numpy.polynomial import Polynomial
from scipy.ndimage import gaussian_filter1d

from scripts.logging.logging import logger
from scripts.summarization.summaries import scale_units

# Python evirons have problem on MacOS to catch LaTex path
os.environ["PATH"] = os.environ["PATH"] + ":/Library/TeX/texbin"

# Set global Seaborn and Matplotlib style for the entire notebook
rc_params = {
    # 'xtick.color':'white', 'ytick.color':'white', 'axes.labelcolor': 'white', 'axes.titlecolor': 'white', 'figure.facecolor': '#00000000',
    "font.size": 14,
    "axes.titlesize": 18,
    "axes.labelsize": 14,
    "axes.titleweight": "bold",
}
sns.set_theme(palette="Set2", color_codes=True, rc=rc_params)
plt.rcParams.update(rc_params)


### Fixed style ###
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

PIPELINE_MARKERS = {"detaxizer": "o", "taxprofiler": "D", "rnaseq": "X", "demo": "*"}

MACHINE_PALETTE = {"Ramses": "#668ec2", "Firefly": "#e7298a"}


### RADAR plot ####
def radar_factory(num_vars, frame="circle"):
    """
    Create a radar chart with `num_vars` Axes.

    This function creates a RadarAxes projection and registers it.

    Parameters
    ----------
    num_vars : int
        Number of variables for radar chart.
    frame : {'circle', 'polygon'}
        Shape of frame surrounding Axes.

    """
    # calculate evenly-spaced axis angles
    theta = np.linspace(0, 2 * np.pi, num_vars, endpoint=False)

    class RadarTransform(PolarAxes.PolarTransform):
        def transform_path_non_affine(self, path):
            # Paths with non-unit interpolation steps correspond to gridlines,
            # in which case we force interpolation (to defeat PolarTransform's
            # autoconversion to circular arcs).
            if path._interpolation_steps > 1:
                path = path.interpolated(num_vars)
            return Path(self.transform(path.vertices), path.codes)

    class RadarAxes(PolarAxes):
        name = "radar"
        PolarTransform = RadarTransform

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            # rotate plot such that the first axis is at the top
            self.set_theta_zero_location("N")

        def fill(self, *args, closed=True, **kwargs):
            """Override fill so that line is closed by default"""
            return super().fill(*args, closed=closed, **kwargs)

        def plot(self, *args, **kwargs):
            """Override plot so that line is closed by default"""
            lines = super().plot(*args, **kwargs)
            for line in lines:
                self._close_line(line)

        def _close_line(self, line):
            x, y = line.get_data()
            # FIXME: markers at x[0], y[0] get doubled-up
            if x[0] != x[-1]:
                x = np.append(x, x[0])
                y = np.append(y, y[0])
                line.set_data(x, y)

        def set_varlabels(self, labels):
            self.set_thetagrids(np.degrees(theta), labels)

        def _gen_axes_patch(self):
            # The Axes patch must be centered at (0.5, 0.5) and of radius 0.5
            # in axes coordinates.
            if frame == "circle":
                return Circle((0.5, 0.5), 0.5)
            elif frame == "polygon":
                return RegularPolygon((0.5, 0.5), num_vars, radius=0.5, edgecolor="k")
            else:
                raise ValueError(f"Unknown value for 'frame': {frame}")

        def _gen_axes_spines(self):
            if frame == "circle":
                return super()._gen_axes_spines()
            elif frame == "polygon":
                # spine_type must be 'left'/'right'/'top'/'bottom'/'circle'.
                spine = Spine(
                    axes=self,
                    spine_type="circle",
                    path=Path.unit_regular_polygon(num_vars),
                )
                # unit_regular_polygon gives a polygon of radius 1 centered at
                # (0, 0) but we want a polygon of radius 0.5 centered at (0.5,
                # 0.5) in axes coordinates.
                spine.set_transform(
                    Affine2D().scale(0.5).translate(0.5, 0.5) + self.transAxes
                )
                return {"polar": spine}
            else:
                raise ValueError(f"Unknown value for 'frame': {frame}")

    register_projection(RadarAxes)
    return theta


### Single pipeline profile
def plot_single_pipeline_profile(
    pipeline_name: str,  # name of the pipeline (used in plot title)
    path_pipeline_dir: str,  # directory containing .tsv run files
    sigma_smoothing: float = 10.0,  # smoothing factor for Gaussian filter
):

    matplotlib.rc("text", usetex=True)  # enable LaTeX rendering for text

    # collect all .tsv files in the given directory
    run_paths = [
        join(path_pipeline_dir, filename)
        for filename in os.listdir(path_pipeline_dir)
        if filename.endswith(".tsv")
    ]

    dfs = []  # list of DataFrames, one per run
    for i, run_path in enumerate(run_paths):
        df = pd.read_csv(run_path, sep="\t").reset_index(drop=False)
        df["power_W"] = df["power_mW"] / 1000  # convert mW to W
        df["run_id"] = i  # add run ID
        dfs.append(df)

    # combine all power columns side by side
    wide = pd.concat([df["power_W"] for df in dfs], axis=1)

    avg_df = wide.mean(axis=1, skipna=True).reset_index()
    std_df = wide.std(axis=1, skipna=True).reset_index()
    avg_df["run_id"] = "average"
    avg_df["std"] = std_df[0]
    avg_df = avg_df.rename(columns={0: "power_W", "index": "index"})

    sns.set_theme(style="darkgrid", palette="muted", color_codes=True)

    _fig, ax = plt.subplots(figsize=(18, 9))
    for i, df in enumerate(dfs):
        ax.plot(
            df["index"] / 2, df["power_W"], alpha=0.5, linewidth=1, label=f"Run {i + 1}"
        )

    smooth_mean = gaussian_filter1d(avg_df["power_W"], sigma=sigma_smoothing)
    smooth_std = gaussian_filter1d(avg_df["std"], sigma=sigma_smoothing)
    ax.plot(avg_df["index"] / 2, smooth_mean, linewidth=3, label="Average (smoothed)")
    ax.fill_between(
        avg_df["index"] / 2,
        smooth_mean - smooth_std,
        smooth_mean + smooth_std,
        alpha=0.3,
        label="Standard deviation",
    )

    ax.set_xlabel("Duration [s]")
    ax.set_ylabel("Powerdraw [W]")

    plt.title(f"Power draw during \\verb|{pipeline_name.capitalize()}|")
    plt.legend()
    plt.show()


### Turbostress plot
def plot_turbostress_readings(
    machine_fits: dict[str, dict],
    turbostress_path: str = os.path.join("dependencies", "ichnos", "data", "ts"),
    degree: int = 2,
    custom_function=None,
):
    for machine, fits in machine_fits.items():
        turbostress_df = pd.DataFrame()
        turbostress_files = [
            join(turbostress_path, filename)
            for filename in os.listdir(turbostress_path)
            if filename.startswith(f"ts-{machine}")
        ]
        for i, file_path in enumerate(turbostress_files):
            df = pd.read_csv(file_path)
            df = df[df["test"] == "CPUStress"]
            df["Replicate"] = f"{machine} {i}"
            turbostress_df = pd.concat([turbostress_df, df])
        turbostress_df = turbostress_df.reset_index()
        turbostress_df["load"] = turbostress_df["load"].astype(int)

        turbostress_df = turbostress_df.sort_values("load")

        # Convert to 1D Array
        X = turbostress_df.get("load").to_numpy()  # type: ignore
        y = turbostress_df.get("PkgWatt").to_numpy()  # type: ignore

        # Fit polynomial function
        poly = Polynomial.fit(X, y, degree)
        y_fit = poly(X)
        plt.plot(X, y_fit, color="red", label=f"Fit of degree {degree}")

        # Plot Ichnos+ fit
        coefficients = fits["ichnos"]
        coefficients.reverse()
        poly = Polynomial(coefficients)
        y_coeff = poly(X)
        plt.plot(X, y_coeff, label="Ichnos+ fit")

        # Plot TDP method
        plt.plot([0, 100], [0, fits["tdp"]], color="purple", label="linear TDP")

        # Plot custom function
        if custom_function:
            y_try = custom_function(X, fits["tdp"])
            plt.plot(X, y_try, label="Function")

        sns.scatterplot(data=turbostress_df, x="load", y="PkgWatt", hue="Replicate")

        plt.xlabel("Load [%]")
        plt.ylabel("Pkg energy [W]")

        plt.title(machine.capitalize())
        plt.tight_layout()
        plt.show()


### Results plot
def combine_summary_dataframes(paths: list[str]) -> pd.DataFrame | None:
    # Read all dataframes
    dfs: list[pd.DataFrame] = []
    for path in paths:
        if not os.path.isfile(path):
            logger.log(f"File not found: {path}", level="WARNING")
            return None
        else:
            df = pd.read_csv(path, sep="\t")
            dfs.append(df)

    # Concatenate
    df = pd.concat(dfs)

    # Rename columns and types
    df["pipeline"] = df["pipeline"].apply(lambda x: f"\\verb|{x}|")
    df.columns = [
        col[0].capitalize() + " ".join(col.split("_"))[1:] for col in df.columns
    ]

    return df.reset_index()


def plot_inset_subplot(
    plot_method,
    inset_label: str,
    df: pd.DataFrame,
    x_label: str,
    y_label: str,
    hue: str,
    ax: Axes,
    ax_inset: Axes | None = None,
    ymax: float = 0.0,
    **kwargs,
) -> tuple[Axes, float]:
    # Extract inset dataframe
    num_x = len(df[x_label].unique())
    df_inset = df[df[x_label] == inset_label]

    # Create an inset axis
    if ax_inset is None:
        ax_inset = inset_axes(
            ax,
            width=f"{100 / (num_x + 1)}%",
            height="33%",
            loc="lower left",
            borderpad=3.5,
        )

    ax_inset = plot_method(
        x=x_label,
        y=y_label,
        hue=hue,
        data=df_inset,
        ax=ax_inset,
        legend=False,
        **kwargs,
    )
    assert isinstance(ax_inset, Axes)

    # Remove legend inside inset
    ax_inset.set_xlabel("")
    ax_inset.set_ylabel("")
    # Deactivate all x-axis labels
    ax_inset.tick_params(
        axis="x", which="both", bottom=False, top=False, labelbottom=False
    )

    # Zoom: choose limits tight around the first group (determines dimensions of inset)
    ymin = 0
    ymax = max(df_inset[y_label].max() * 1.175, ymax)
    ax_inset.set_ylim(ymin, ymax)

    # Style border
    for spine in ax_inset.spines.values():
        spine.set_edgecolor("grey")
        spine.set_linewidth(1.2)

    # Draw connector lines between inset and original axis
    mark_inset(
        ax,
        ax_inset,
        loc1=3,
        loc2=4,
        facecolor="none",
        edgecolor="grey",
        linewidth=0.75,
        capstyle="projecting",
    )

    return ax_inset, ymax


def plot_summary_box_arrows(
    run_folder: str | list[str],
    plugin_summary: str = "summary_plugin_runs.tsv",
    wattmeter_summary: str = "summary_wattmeter_runs.tsv",
    ichnos_summary: str = "summary_ichnos_linear_runs.tsv",
    rapl_summary: str = "summary_rapl_runs.tsv",
    arrow_tuples: list[tuple[str, str]] | None = None,
    show: bool = False,
):
    if arrow_tuples is None:
        arrow_tuples = [
            ("nf-co2footprint (linear TDP)", "Watt-Meter"),
            ("Ichnos (linear fit)", "Watt-Meter"),
        ]

    matplotlib.rc("text", usetex=True)

    hue = "Observation method"
    x_label = "Pipeline"
    y_label = "Total energy consumption[Wh]"
    background_adjusted_col = "Energy consumption[Wh]"
    cpu_col = "Energy consumption CPU[Wh]"
    mem_col = "Energy consumption memory[Wh]"

    if isinstance(run_folder, list):
        df = pd.concat(
            [
                combine_summary_dataframes(
                    [
                        join(df, summary)
                        for summary in [
                            plugin_summary,
                            wattmeter_summary,
                            ichnos_summary,
                            rapl_summary,
                        ]
                    ]
                )
                for df in run_folder
            ]
        )
        run_folder = run_folder[0]
    else:
        df = combine_summary_dataframes(
            [
                join(run_folder, summary)
                for summary in [
                    plugin_summary,
                    wattmeter_summary,
                    ichnos_summary,
                    rapl_summary,
                ]
            ]
        )

    if df is None:
        logger.log(
            "Aborting plot because at least one summary dataframe is missing.",
            level="ERROR",
            verbosity=2,
        )
        return

    pipelines = df[x_label].unique()
    observation_methods = df[hue].unique()

    ### MAIN PLOT ###
    fig, ax = plt.subplots(figsize=(12, 6))
    plot_kwargs = {
        "estimator": "mean",
        "errorbar": "sd",
        "capsize": 0.1,
        "alpha": 0.75,
        "err_kws": {"linewidth": 1},
    }
    ax = sns.barplot(x=x_label, y=y_label, hue=hue, data=df, ax=ax, **plot_kwargs)

    #### INSET AXIS (ZOOM) ###
    inset_label = "\\verb|demo|"
    ax_inset, _ymax = plot_inset_subplot(
        sns.barplot, inset_label, df, x_label, y_label, hue=hue, ax=ax, **plot_kwargs
    )

    # Collect the generated bars on the axis as BBoxes of their rectangles
    observation_i = 0
    bar_boxes = []
    pipeline_boxes = []
    for patch in ax.patches:
        if isinstance(patch, Rectangle) and patch.get_xy() != (0, 0):
            pipeline_boxes.append(patch)
        if len(pipeline_boxes) == len(pipelines):
            bar_boxes.append([observation_methods[observation_i]] + pipeline_boxes)
            pipeline_boxes = []
            observation_i += 1
    cols = [hue] + pipelines.tolist()
    bar_df = pd.DataFrame(bar_boxes, columns=cols).set_index(hue)

    ### DEFINE CPU/MEMORY Overlay ###
    # compute medians per (generation, pipeline)
    cpu_estimators = {}
    mem_estimators = {}
    for observation_method in observation_methods:
        for p in pipelines:
            subset = df[(df[x_label] == p) & (df[hue] == observation_method)]
            cpu_estimators[(observation_method, p)] = (
                0.0
                if subset.empty or subset[cpu_col].isna().all(axis=None)
                else float(np.nanmean(subset[cpu_col]))
            )
            mem_estimators[(observation_method, p)] = (
                0.0
                if subset.empty or subset[mem_col].isna().all(axis=None)
                else float(np.nanmean(subset[mem_col]))
            )

    # iterate the bar_df (index is generation method; columns are pipelines)
    for observation_method, row in bar_df.iterrows():
        for p in pipelines:
            patch = row[p]
            bbox = patch.get_bbox()

            # compute rectangle position/width in data coordinates
            x0 = bbox.x0
            x1 = bbox.x1
            width = x1 - x0
            center = x0 + width / 2
            facecolor = patch.get_facecolor()

            cpu_h = cpu_estimators.get((observation_method, p), 0.0)
            mem_h = mem_estimators.get((observation_method, p), 0.0)

            # choose which axis to draw on (inset or main)
            # if you want the inset to also show hatch overlays for its pipeline, check
            target_ax = ax_inset if p == inset_label else ax

            # Add background bar
            background_adjusted = df[
                (df[x_label] == p) & (df[hue] == observation_method)
            ][background_adjusted_col]
            background_adjusted_estimator = background_adjusted.mean()
            background_adjusted_deviation = background_adjusted.std()
            background_adjusted = background_adjusted.values
            assert isinstance(background_adjusted, np.ndarray)

            target_ax.bar(
                center, background_adjusted_estimator, width, facecolor=facecolor
            )
            target_ax.errorbar(
                center,
                background_adjusted_estimator,
                [[background_adjusted_deviation], [background_adjusted_deviation]],
                capsize=2,
                linewidth=1,
                color="grey",
            )

            # Draw CPU rectangle (bottom at 0)
            if cpu_h > 0:
                cpu_rect = Rectangle(
                    (x0, 0.0),
                    width,
                    cpu_h,
                    facecolor="none",
                    edgecolor="black",
                    linewidth=0.1,
                    alpha=0.15,
                    hatch="//",
                    zorder=5,
                    transform=target_ax.transData,
                )
                target_ax.add_patch(cpu_rect)

            # Draw Memory rectangle (bottom at cpu_h)
            if mem_h > 0:
                mem_rect = Rectangle(
                    (x0, cpu_h),
                    width,
                    mem_h,
                    facecolor="none",
                    edgecolor="black",
                    linewidth=0.1,
                    alpha=0.15,
                    hatch="\\\\",
                    zorder=6,
                    transform=target_ax.transData,
                )
                target_ax.add_patch(mem_rect)

    ### PAIRWISE AVG Difference ###
    for pipeline in pipelines:
        pipeline_data = df[df[x_label] == pipeline]

        # Iterate over groupings (plugin -> measurements <- ichnos)
        for compared_method, measurement_method in arrow_tuples:
            difference_col = (
                background_adjusted_col
                if compared_method == "nf-co2footprint (linear TDP)"
                else y_label
            )
            comp_vals = (
                pipeline_data[pipeline_data[hue] == compared_method]
                .sort_values("Timestamp")[difference_col]
                .values
            )
            meas_vals = (
                pipeline_data[pipeline_data[hue] == measurement_method]
                .sort_values("Timestamp")[difference_col]
                .values
            )

            if len(comp_vals) == 0 or len(meas_vals) == 0:
                continue

            # (estimate - reference) / reference, matching the MPE convention used
            # elsewhere (+ = overestimation relative to the reference method).
            relative_diffs = [
                (x - y) / y for x, y in zip(comp_vals, meas_vals) if y != 0
            ]

            percent_diff = np.mean(relative_diffs) * 100
            label = f"{percent_diff:+.0f}\\%"

            compared_bar = bar_df[pipeline][compared_method].get_bbox()
            measured_bar = bar_df[pipeline][measurement_method].get_bbox()

            x_compared = (compared_bar.x0 + compared_bar.x1) / 2
            x_measured = (measured_bar.x0 + measured_bar.x1) / 2
            x_center = (x_measured + x_compared) / 2

            base_y_arrow = max(np.max(comp_vals), np.max(meas_vals)) * 1.01

            # Annotate the right axis, depending whether the plot has zoom
            if pipeline == inset_label:
                plot_ax = ax_inset
            else:
                plot_ax = ax

            # Draw arrow
            plot_ax.annotate(
                "",
                xy=(x_measured, base_y_arrow),
                xytext=(x_compared, base_y_arrow),
                arrowprops={"arrowstyle": "-|>", "color": "#838383", "lw": 1.25},
            )

            # Add pairwise average difference
            plot_ax.text(
                x_center,
                base_y_arrow + 0.025,
                label,
                ha="center",
                va="bottom",
                fontsize=11,
            )

    # Legend
    cpu_patch = mpatches.Patch(
        facecolor="none",  # transparent
        edgecolor="black",
        hatch="///",
        label="CPU energy",
        alpha=0.25,
    )

    mem_patch = mpatches.Patch(
        facecolor="none",
        edgecolor="black",
        hatch="\\\\\\",
        label="Memory energy",
        alpha=0.25,
    )

    dynamic_patch = mpatches.Patch(
        facecolor="grey", edgecolor="none", label="dynamic", alpha=1.0
    )

    total_patch = mpatches.Patch(
        facecolor="grey", edgecolor="none", label="background", alpha=0.5
    )

    handles, labels = ax.get_legend_handles_labels()

    first_legend = ax.legend(title=hue, handles=handles, labels=labels, frameon=True)

    fig = ax.figure
    fig.canvas.draw()
    bbox1 = first_legend.get_window_extent()
    bbox1_axes = bbox1.transformed(ax.transAxes.inverted())
    y_bottom = bbox1_axes.y0

    ax.legend(
        title="Energy composition",
        handles=[(cpu_patch, mem_patch), (dynamic_patch, total_patch)],
        labels=["CPU / Memory", " Dynamic / Total"],
        handler_map={tuple: HandlerTuple(ndivide=None, pad=0)},
        loc="upper left",
        bbox_to_anchor=(0, y_bottom),
        frameon=True,
    )
    ax.add_artist(first_legend)

    # Limits
    y_max = df[y_label].max() * 1.05
    ax.set_ylim(0, y_max)
    ax.set_xlabel(x_label, labelpad=10)
    ax.set_ylabel(y_label, labelpad=10)

    # Title
    ax.set_title(
        "Energy consumption across multiple workflows with selected average pairwise relative distances",
        fontdict={"size": 12},
    )

    # Plot
    plt.tight_layout()

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    figures_dir = join(run_folder, "..", "figures")
    if not os.path.isdir(figures_dir):
        os.makedirs(figures_dir)
    plt.savefig(join(figures_dir, f"summary_box_arrows_{timestamp}.png"), dpi=600)
    if show:
        plt.show()


def plot_trace_box(pipeline_folder: str, show: bool = False):
    matplotlib.rc("text", usetex=True)

    x_label = "name"
    y_label = "Energy consumption[Wh]"
    cpu_col = "Energy consumption CPU[Wh]"
    mem_col = "Energy consumption memory[Wh]"

    dfs = []
    for file in os.listdir(pipeline_folder):
        if file.startswith("co2footprint_trace"):
            trace_file = join(pipeline_folder, file)
            df = pd.read_csv(trace_file, sep="\t")
            df = df.rename(
                columns={"raw_energy_processor": cpu_col, "raw_energy_memory": mem_col}
            )
            df[mem_col] = df[mem_col].apply(lambda x: scale_units(x, None, "Wh", ""))
            df[cpu_col] = df[cpu_col].apply(lambda x: scale_units(x, None, "Wh", ""))

            df = df.groupby(x_label).sum()
            df = df.reset_index()
            df[x_label] = [
                f"{row[x_label].split(':')[-1]}" for i, row in df.iterrows()
            ]  #  - {row['task_id']}

            df = df[[x_label, cpu_col, mem_col]]
            df[y_label] = df[cpu_col] + df[mem_col]

            dfs.append(df)

    df = pd.concat(dfs)
    df.groupby(x_label).mean()

    df = df[df[y_label] > 1.0]

    names = df[x_label].unique()

    ### MAIN PLOT ###
    _fig, ax = plt.subplots(figsize=(18, 9))
    ax = sns.barplot(
        x=x_label, y=y_label, data=df, ax=ax, capsize=0.1, err_kws={"linewidth": 1.5}
    )

    # Collect the generated bars on the axis as BBoxes of their rectangles
    bar_boxes = {}
    name_i = 0
    for patch in ax.patches:
        if (
            isinstance(patch, Rectangle)
            and patch.get_xy() != (0, 0)
            and patch.get_alpha() is None
        ):
            bar_boxes[names[name_i]] = patch.get_bbox()
            name_i += 1

    ### DEFINE CPU/MEMORY Overlay ###
    # compute medians per (generation, pipeline)
    cpu_medians = {}
    mem_medians = {}
    for name in names:
        subset = df[(df[x_label] == name)]
        cpu_medians[name] = (
            0.0
            if subset.empty or subset[cpu_col].isna().all(axis=None)
            else float(np.nanmedian(subset[cpu_col]))
        )
        mem_medians[name] = (
            0.0
            if subset.empty or subset[mem_col].isna().all(axis=None)
            else float(np.nanmedian(subset[mem_col]))
        )

    # iterate the bar_df (index is generation method; columns are pipelines)
    for name, bbox in bar_boxes.items():
        # compute rectangle position/width in data coordinates
        x0 = bbox.x0
        width = bbox.x1 - bbox.x0

        cpu_h = cpu_medians.get(name, 0.0)
        mem_h = mem_medians.get(name, 0.0)

        # Draw CPU rectangle (bottom at 0)
        if cpu_h > 0:
            cpu_rect = Rectangle(
                (x0, 0.0),
                width,
                cpu_h,
                facecolor="none",
                edgecolor="black",
                linewidth=0.1,
                alpha=0.15,
                hatch="//",
                zorder=5,
                transform=ax.transData,
            )
            ax.add_patch(cpu_rect)

        # Draw Memory rectangle (bottom at cpu_h)
        if mem_h > 0:
            mem_rect = Rectangle(
                (x0, cpu_h),
                width,
                mem_h,
                facecolor="none",
                edgecolor="black",
                linewidth=0.1,
                alpha=0.15,
                hatch="\\\\",
                zorder=6,
                transform=ax.transData,
            )
            ax.add_patch(mem_rect)

    # Legend
    cpu_patch = mpatches.Patch(
        facecolor="none",  # transparent
        edgecolor="black",
        hatch="///",
        label="CPU energy",
        alpha=0.25,
    )

    mem_patch = mpatches.Patch(
        facecolor="none",
        edgecolor="black",
        hatch="\\\\\\",
        label="Memory energy",
        alpha=0.25,
    )
    handles, labels = ax.get_legend_handles_labels()

    # Append CPU/memory handles AFTER hue-related ones
    handles.extend([cpu_patch, mem_patch])
    labels.extend(["CPU energy", "Memory energy"])

    y_max = df[y_label].max() * 1.05
    ax.set_ylim(0, y_max)
    ax.set_xlabel(x_label, labelpad=10)
    ax.set_ylabel(y_label, labelpad=10)
    plt.xticks(ha="right", size=8, rotation=45)
    plt.tight_layout()

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    figures_dir = join(pipeline_folder, "..", "..", "figures")
    if not os.path.isdir(figures_dir):
        os.makedirs(figures_dir)
    plt.savefig(join(figures_dir, f"trace_box_{timestamp}.png"), dpi=600)
    if show:
        plt.show()


def plot_cross_comparison(
    version_path: str,
    runs: list[str],
    summaries=None,
    figures_dir: str | None = None,
    show: bool = False,
):
    if summaries is None:
        summaries = ["summary_wattmeter_runs.tsv", "summary_plugin_runs.tsv"]

    matplotlib.rc("text", usetex=True)

    hue = "Run"
    x_label = "Pipeline"
    y_label = "Energy consumption[Wh]"

    ### MAIN PLOT ###
    _fig, ax = plt.subplots(figsize=(12, 6))
    plot_method = sns.boxplot
    plot_kwargs = {}

    ax_inset = None
    inset_max = 0.0
    y_max = 0.0
    for i, summary in enumerate(summaries):
        summary_paths = [
            os.path.join(version_path, run, "summaries", summary) for run in runs
        ]
        df = combine_summary_dataframes(summary_paths)
        if df is None:
            logger.log(
                "Aborting plot because at least one summary dataframe is missing.",
                level="ERROR",
                verbosity=2,
            )
            return

        ax = plot_method(x=x_label, y=y_label, hue=hue, data=df, ax=ax, **plot_kwargs)

        #### INSET AXIS (ZOOM) ###
        inset_label = "\\verb|demo|"
        if i == 0:
            ax_inset, inset_max = plot_inset_subplot(
                plot_method,
                inset_label,
                df,
                x_label,
                y_label,
                hue=hue,
                ax=ax,
                **plot_kwargs,
            )
        else:
            assert ax_inset
            ax_inset, inset_max = plot_inset_subplot(
                plot_method,
                inset_label,
                df,
                x_label,
                y_label,
                hue=hue,
                ax=ax,
                ax_inset=ax_inset,
                ymax=inset_max,
                **plot_kwargs,
            )

        y_max = max(df[y_label].max() * 1.05, y_max)

        ax.set_ylim(0, y_max)
        ax.set_xlabel(x_label, labelpad=10)
        ax.set_ylabel(y_label, labelpad=10)
        handles, labels = ax.get_legend_handles_labels()

        unique = dict(zip(labels, handles))

        ax.legend(unique.values(), unique.keys())

    plt.title("Cross comparison of permutation runs")
    plt.tight_layout()

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    if figures_dir:
        if not os.path.isdir(figures_dir):
            os.makedirs(figures_dir)
        plt.savefig(
            join(figures_dir, f"summary_cross_comparison_{timestamp}.png"), dpi=600
        )
    if show:
        plt.show()


def plot_plugin_impact(
    version_path: str,
    runs: list[str] | None = None,
    summary="summary_wattmeter_runs.tsv",
    figures_dir: str | None = None,
    show: bool = False,
):
    if runs is None:
        runs = ["standard", "without-plugin"]

    matplotlib.rc("text", usetex=True)

    hue = "Run"
    x_label = "Pipeline"
    y_label = "Total energy consumption[Wh]"
    background_adjusted_col = "Energy consumption[Wh]"
    cpu_col = "Energy consumption CPU[Wh]"
    mem_col = "Energy consumption memory[Wh]"

    # Collect summaries
    summary_paths = []
    for run in runs:
        summary_paths.append(os.path.join(version_path, run, "summaries", summary))
    df = combine_summary_dataframes(summary_paths)
    if df is None:
        logger.log(
            "Aborting plot because at least one summary dataframe is missing.",
            level="ERROR",
            verbosity=2,
        )
        return

    x_labels = df[x_label].unique()
    hues = df[hue].unique()

    ### MAIN PLOT ###
    _fig, ax = plt.subplots(figsize=(12, 6))
    ax = sns.barplot(
        x=x_label,
        y=y_label,
        hue=hue,
        data=df,
        ax=ax,
        capsize=0.1,
        err_kws={"linewidth": 1.5},
    )

    #### INSET AXIS (ZOOM) ###
    inset_label = "\\verb|demo|"
    ax_inset, _ymax = plot_inset_subplot(
        sns.barplot,
        inset_label,
        df,
        x_label,
        y_label,
        hue=hue,
        ax=ax,
        capsize=0.1,
        estimator="median",
        err_kws={"linewidth": 1.5},
    )

    # Collect the generated bars on the axis as BBoxes of their rectangles
    hue_i = 0
    bar_boxes = []
    pipeline_boxes = []
    for patch in ax.patches:
        if (
            isinstance(patch, Rectangle)
            and patch.get_xy() != (0, 0)
            and patch.get_alpha() is None
        ):
            pipeline_boxes.append(patch)
        if len(pipeline_boxes) == len(x_labels):
            bar_boxes.append([hues[hue_i]] + pipeline_boxes)
            pipeline_boxes = []
            hue_i += 1
    cols = [hue] + x_labels.tolist()
    bar_df = pd.DataFrame(bar_boxes, columns=cols).set_index(hue)

    if cpu_col in df.columns or mem_col in df.columns:
        ### DEFINE CPU/MEMORY Overlay ###
        # compute medians per (generation, pipeline)
        cpu_medians = {}
        mem_medians = {}
        for hue_val in hues:
            for x_l in x_labels:
                subset = df[(df[x_label] == x_l) & (df[hue] == hue_val)]
                cpu_medians[(hue_val, x_l)] = (
                    0.0
                    if subset.empty or subset[cpu_col].isna().all(axis=None)
                    else float(np.nanmedian(subset[cpu_col]))
                )
                mem_medians[(hue_val, x_l)] = (
                    0.0
                    if subset.empty or subset[mem_col].isna().all(axis=None)
                    else float(np.nanmedian(subset[mem_col]))
                )

        # iterate the bar_df (index is generation method; columns are pipelines)
        for hue_val, row in bar_df.iterrows():
            for x_l in x_labels:
                patch = row[x_l]
                bbox = patch.get_bbox()

                # compute rectangle position/width in data coordinates
                x0 = bbox.x0
                x1 = bbox.x1
                width = x1 - x0
                center = x0 + width / 2
                facecolor = patch.get_facecolor()

                cpu_h = cpu_medians.get((hue_val, x_l), 0.0)
                mem_h = mem_medians.get((hue_val, x_l), 0.0)

                # choose which axis to draw on (inset or main)
                # if you want the inset to also show hatch overlays for its pipeline, check
                target_ax = ax_inset if x_l == inset_label else ax

                # Add background bar
                background_adjusted = df[(df[x_label] == x_l) & (df[hue] == hue_val)][
                    background_adjusted_col
                ]
                background_adjusted_median = background_adjusted.median()
                background_adjusted_lower = background_adjusted.quantile(0.025)
                background_adjusted_upper = background_adjusted.quantile(0.975)
                background_adjusted = background_adjusted.values
                assert isinstance(background_adjusted, np.ndarray)

                target_ax.bar(
                    center, background_adjusted_median, width, facecolor=facecolor
                )
                target_ax.errorbar(
                    center,
                    background_adjusted_median,
                    [
                        [background_adjusted_median - background_adjusted_lower],
                        [background_adjusted_upper - background_adjusted_median],
                    ],
                    capsize=2,
                    linewidth=1.5,
                    color="grey",
                )

                # Draw CPU rectangle (bottom at 0)
                if cpu_h > 0:
                    cpu_rect = Rectangle(
                        (x0, 0.0),
                        width,
                        cpu_h,
                        facecolor="none",
                        edgecolor="black",
                        linewidth=0.1,
                        alpha=0.15,
                        hatch="//",
                        zorder=5,
                        transform=target_ax.transData,
                    )
                    target_ax.add_patch(cpu_rect)

                # Draw Memory rectangle (bottom at cpu_h)
                if mem_h > 0:
                    mem_rect = Rectangle(
                        (x0, cpu_h),
                        width,
                        mem_h,
                        facecolor="none",
                        edgecolor="black",
                        linewidth=0.1,
                        alpha=0.15,
                        hatch="\\\\",
                        zorder=6,
                        transform=target_ax.transData,
                    )
                    target_ax.add_patch(mem_rect)

        # Legend
        cpu_patch = mpatches.Patch(
            facecolor="none",  # transparent
            edgecolor="black",
            hatch="///",
            label="CPU energy",
            alpha=0.25,
        )

        mem_patch = mpatches.Patch(
            facecolor="none",
            edgecolor="black",
            hatch="\\\\\\",
            label="Memory energy",
            alpha=0.25,
        )
        handles, labels = ax.get_legend_handles_labels()

        # Append CPU/memory handles AFTER hue-related ones
        handles.extend([cpu_patch, mem_patch])
        labels.extend(["CPU energy", "Memory energy"])

        ax.legend(handles, labels, title=hue)

    y_max = df[y_label].max() * 1.05
    ax.set_ylim(0, y_max)
    ax.set_xlabel(x_label, labelpad=10)
    ax.set_ylabel(y_label, labelpad=10)
    plt.tight_layout()

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    if figures_dir:
        if not os.path.isdir(figures_dir):
            os.makedirs(figures_dir)
        plt.savefig(
            join(figures_dir, f"summary_plugin_impact_{timestamp}.png"), dpi=600
        )
    if show:
        plt.show()


def plot_pipeline_resources(
    version_path: str,
    runs: list[str] | None = None,
    figures_dir: str | None = None,
    show: bool = False,
):
    if runs is None:
        runs = ["standard", "heavy", "without-plugin"]

    # Collect execution trace paths for each pipline
    execution_trace_paths = []
    for run in runs:
        summaries_path = join(version_path, run, "summaries")
        execution_trace_paths += [
            join(summaries_path, file)
            for file in os.listdir(summaries_path)
            if file.startswith("summary_execution_trace")
        ]
    df = pd.concat([pd.read_csv(path, sep="\t") for path in execution_trace_paths])

    df["Preparation[s]"] = df["duration[s]"] - df["runtime[s]"]
    df.columns = [
        col[0].capitalize() + " ".join(col.split("_"))[1:] for col in df.columns
    ]
    df = df.rename(columns={"Cpu usage[%]": "CPU usage[%]", "Cpus": "CPUs"})

    metrics = [
        "Runtime[s]",
        "Preparation[s]",
        r"CPU usage[%]",
        "CPUs",
        "Memory[GB]",
        "Utilized memory[GB]",
        "Read[GB]",
        "Write[GB]",
    ]
    normalizers = {metric: df[metric].max() for metric in metrics}
    normalizers[r"CPU usage[%]"] = 100.0
    spoke_labels = [
        f"{metric}\nnorm: {round(normalizers[metric], 2)}" for metric in metrics
    ]

    pipelines = df["Pipeline"].unique()

    # Angular distance
    theta = radar_factory(num_vars=len(spoke_labels), frame="polygon")

    # Style
    ncols = 2
    nrows = int(np.ceil(len(pipelines) / ncols))
    fig, axs = plt.subplots(
        figsize=(12, 9), nrows=nrows, ncols=ncols, subplot_kw={"projection": "radar"}
    )
    fig.subplots_adjust(wspace=0.25, hspace=0.20, top=0.85, bottom=0.05)

    colors = ["blue", "orange", "red", "green", "yellow", "cyan", "violet"]

    # Plot the piplines on separate Axes
    for c, (ax, pipeline) in enumerate(zip(axs.flat, pipelines)):
        df_pipeline = df[df["Pipeline"] == pipeline]
        ax.set_rgrids([0.2, 0.4, 0.6, 0.8, 1.0])
        ax.set_title(pipeline)
        for i, run in enumerate(runs):
            df_pipeline_run = df_pipeline[df_pipeline["Run"] == run]

            data = [
                df_pipeline_run[metric].mean() / normalizers[metric]
                for metric in metrics
            ]
            ax.plot(theta, data, color=colors[i])
            ax.fill(theta, data, facecolor=colors[i], alpha=0.25, label="_nolegend_")
        if c == 0:
            ax.set_varlabels(spoke_labels)
        else:
            ax.set_varlabels(metrics)
        for label in ax.get_xticklabels():
            label.set_y(label.get_position()[1] - 0.2)

    # add legend relative to top-left plot
    legend = fig.legend(runs, title="Run conditions", loc="center", fontsize="small")  # noqa: F841

    fig.suptitle("Pipeline resource utilization of different run conditions")

    plt.tight_layout()

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    if figures_dir:
        if not os.path.isdir(figures_dir):
            os.makedirs(figures_dir)
        plt.savefig(
            join(figures_dir, f"summary_pipeline_stats_{timestamp}.png"), dpi=600
        )
    if show:
        plt.show()


def plot_pipeline_resources_detailed(
    version_path: str,
    runs: list[str] | None = None,
    figures_dir: str | None = None,
    show: bool = False,
):
    if runs is None:
        runs = ["standard", "heavy"]

    # Collect execution trace path summaries
    execution_trace_paths = []
    for run in runs:
        summaries_path = join(version_path, run, "summaries")
        execution_trace_paths += [
            join(summaries_path, file)
            for file in os.listdir(summaries_path)
            if file.startswith("summary_execution_trace")
        ]
    df = pd.concat([pd.read_csv(path, sep="\t") for path in execution_trace_paths])

    # Adjust columns
    df["Preparation[s]"] = df["duration[s]"] - df["runtime[s]"]
    df.columns = [
        col[0].capitalize() + " ".join(col.split("_"))[1:] for col in df.columns
    ]
    df = df.rename(columns={"Cpu usage[%]": "CPU usage[%]", "Cpus": "CPUs"})

    # Define relevant protion of df
    metrics = [
        "Runtime[s]",
        "Preparation[s]",
        r"CPU usage[%]",
        "CPUs",
        "Memory[GB]",
        "Utilized memory[GB]",
        "Read[GB]",
        "Write[GB]",
    ]
    plot_df = df[["Pipeline", *metrics]]

    # Define normalizers
    normalizers = {metric: df[metric].max() for metric in metrics}
    normalizers[r"CPU usage[%]"] = 100.0
    labels = {
        metric: f"{metric}\nnorm: {round(normalizers[metric], 2)}" for metric in metrics
    }
    # Compute norm
    for metric in metrics:
        plot_df[labels[metric]] = plot_df[metric].values / normalizers[metric]
    plot_df = plot_df[["Pipeline", *labels.values()]]

    # Plotting
    _fig, ax = plt.subplots(figsize=(12, 9))
    colors = ["blue", "orange", "red", "green", "yellow", "cyan", "violet"]
    pd.plotting.parallel_coordinates(plot_df, "Pipeline", color=colors, ax=ax)

    plt.title("Parallel coordinates plot with normalized execution trace values")
    plt.tight_layout()

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    if figures_dir:
        if not os.path.isdir(figures_dir):
            os.makedirs(figures_dir)
        plt.savefig(
            join(figures_dir, f"summary_pipeline_stats_detailed_{timestamp}.png"),
            dpi=600,
        )
    if show:
        plt.show()


def faceted_scatter_plot(
    data: pd.DataFrame,
    estimation_label: str = "Plugin[Wh]",
    measured_label: str = "Wattmeter[Wh]",
    machine_colors: dict[str, str] = MACHINE_PALETTE,
    machines: list[str] | None = None,
    save: bool = False,
    save_dir="out/figures",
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
    for ax, pipeline in zip(grid.axes.flat, data["pipeline"].unique()):
        # Extract pipeline data
        pipeline_df = data[data["pipeline"] == pipeline]

        # Extract estimated and measured values for the current pipeline
        x_estimated = pipeline_df[estimation_label].values
        y_measured = pipeline_df[measured_label].values

        ax.set_title(f"{pipeline} (≈{y_measured.mean():.0f} Wh)")

        # Calculate error values
        r_squared = np.corrcoef(x_estimated, y_measured)[0, 1] ** 2
        mape = np.mean(np.abs((y_measured - x_estimated) / y_measured)) * 100

        # Add background color for text box
        ax.text(
            0.05,
            0.95,
            f"$R^2$: {r_squared:.2f}\nMAPE: {mape:.2f}%",
            transform=ax.transAxes,
            verticalalignment="top",
            bbox={"boxstyle": "round,pad=0.5", "facecolor": "white", "alpha": 0.5},
        )

        # Add mean point for each machine
        for machine in machines:
            machine_df = pipeline_df[pipeline_df["machine"] == machine]
            x_mean = np.mean(machine_df[estimation_label])
            y_mean = np.mean(machine_df[measured_label])

            # Scatter plot of all values
            ax.scatter(
                machine_df[estimation_label],
                machine_df[measured_label],
                marker=".",
                color=machine_colors[machine],
                label=machine,
            )
            # Use scatter to plot the mean point with a distinct marker and color and a bigger size
            ax.scatter(
                x_mean,
                y_mean,
                marker="1",
                color="black",
                s=100,
                alpha=0.75,
                label=f"{machine} (mean)",
            )

        # Add diagonal line to each facet
        ax.plot(
            ax.get_xlim(),
            ax.get_ylim(),
            ls="--",
            color="grey",
            alpha=0.5,
            label="Perfect estimation (1:1)",
        )

    plt.legend(title="Legend", loc="lower right")
    fig = grid.figure

    fig.tight_layout()

    if save:
        os.makedirs(save_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fig.savefig(
            os.path.join(save_dir, f"faceted_scatter_{ts}.png"),
            dpi=300,
            bbox_inches="tight",
        )

    return fig
