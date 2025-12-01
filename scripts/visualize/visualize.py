import os
from os.path import join
from datetime import datetime

from matplotlib.axes import Axes
import numpy as np
from numpy.polynomial import Polynomial
import pandas as pd

import matplotlib
import matplotlib.pyplot as plt
import seaborn as sns
from matplotlib.patches import Rectangle
from mpl_toolkits.axes_grid1.inset_locator import inset_axes, mark_inset

# Python evirons have problem on MacOS to catch LaTex path
os.environ["PATH"] = (os.environ["PATH"] + ":/Library/TeX/texbin")

# Set global Seaborn and Matplotlib style for the entire notebook
rc_params = {
    # 'xtick.color':'white', 'ytick.color':'white', 'axes.labelcolor': 'white', 'axes.titlecolor': 'white', 'figure.facecolor': '#00000000',
    'font.size': 14, "axes.titlesize": 18, "axes.labelsize": 14, "axes.titleweight": "bold", 
}
sns.set_theme(palette="Set2", color_codes=True, rc=rc_params)
plt.rcParams.update( rc_params )

### Turbostress plot
def plot_turbostress_readings(
        machine_fits: dict[str, list[float]],
        turbostress_path: str = os.path.join("dependencies", "ichnos", "data", "ts"),
        degree: int = 2
    ):
    for machine, coefficients in machine_fits.items():
        turbostress_df = pd.DataFrame()
        turbostress_files = [join(turbostress_path, filename) for filename in os.listdir(turbostress_path) if filename.startswith(f"ts-{machine}")]
        for i, file_path in enumerate(turbostress_files):
            df = pd.read_csv(file_path)
            df = df[df["test"] == "CPUStress"]
            df["replicate"] = f"{machine} {i}"
            turbostress_df = pd.concat([turbostress_df, df])
        turbostress_df = turbostress_df.reset_index()
        turbostress_df["load"] = turbostress_df["load"].astype(int)

        turbostress_df = turbostress_df.sort_values("load")

        # Convert to 1D Array
        X = turbostress_df.get("load").to_numpy() # type: ignore
        y = turbostress_df.get("PkgWatt").to_numpy() # type: ignore

        # Plot Ichnos fit
        coefficients.reverse()
        poly = Polynomial(coefficients)
        y_coeff = poly(X)
        plt.plot(X, y_coeff, label="Ichnos fit")

        # Fit polynomial function
        poly = Polynomial.fit(X, y, degree)
        y_fit = poly(X)
        plt.plot(X, y_fit, color="red", label=f"Fit of degree {degree}")
        

        sns.scatterplot(data=turbostress_df, x="load", y="PkgWatt", hue="Replicate")
        plt.show()


### Results plot
def combine_summary_dataframes(
        run_folder: str,
        plugin_summary: str = "summary_plugin_runs.tsv",
        measurement_summary: str = "summary_measurement_runs.tsv",
        ichnos_summary:str = "summary_ichnos_runs.tsv",
        perf_summary:str = "summary_perf_runs.tsv",
        generation = "Generation method",
        x_label = "Pipeline",
        y_label = "Energy consumption[Wh]",
    ) -> pd.DataFrame:
    # Read all dataframes
    plugin_df = pd.read_csv(join(run_folder, plugin_summary), sep="\t")
    measurement_df = pd.read_csv(join(run_folder, measurement_summary), sep="\t")
    ichnos_df = pd.read_csv(join(run_folder, ichnos_summary), sep="\t")
    ichnos_df = ichnos_df[ichnos_df["power_model"] == "linear"]         # Select only linear Ichnos model
    perf_df = pd.read_csv(join(run_folder, perf_summary), sep="\t")

    # Concatenate
    df = pd.concat([plugin_df, measurement_df, ichnos_df, perf_df])

    # Rename columns and types≈
    rename_type = {"plugin": "nf-co2footprint (linear TDP)", "measurement": "Watt-Meter", "ichnos": "Ichnos (linear fit)", "perf": "RAPL"}
    df["type"] = df["type"].apply(lambda x: rename_type.get(x))
    df["pipeline"] = df["pipeline"].apply(lambda x: f"\\verb|{x}|")
    df = df.rename(columns={"energy_consumption[Wh]": y_label, 
                            "pipeline": x_label, 
                            "type": generation})
    
    return df.reset_index()


def plot_inset_subplot(inset_label: str, df: pd.DataFrame, x_label: str, y_label: str, hue: str, ax: Axes) -> Axes:
    # Extract inset dataframe
    df_inset = df[df[x_label] == inset_label]

    # Create an inset axis
    ax_inset = inset_axes(ax, width="25%", height="33%", loc='lower left', borderpad=4)

    sns.barplot(x=x_label, y=y_label, hue=hue, data=df_inset, ax=ax_inset, errorbar=("pi", 95), capsize=0.1, estimator="median", err_kws={'linewidth': 1.5})

    # Remove legend inside inset
    ax_inset.get_legend().remove()
    ax_inset.set_xlabel("")
    ax_inset.set_ylabel("")
    # Deactivate all x-axis labels
    ax_inset.tick_params(axis='x', which='both', bottom=False, top=False, labelbottom=False) 

    # Zoom: choose limits tight around the first group (determines dimensions of inset)
    ymin = 0
    ymax = df_inset[y_label].max() * 1.15
    ax_inset.set_ylim(ymin, ymax)

    # Keep only left x-tick label
    ax_inset.set_xticklabels([inset_label])

    # Style border
    for spine in ax_inset.spines.values():
        spine.set_edgecolor("black")
        spine.set_linewidth(1.2)

    # Draw connector lines between inset and original axis
    mark_inset(ax, ax_inset, loc1=3, loc2=4, fc="none", ec="0.4", lw=0.75)
    
    return ax_inset


def plot_summary_box_arrows(
        run_folder: str,
        plugin_summary: str = "summary_plugin_runs.tsv",
        measurement_summary: str = "summary_measurement_runs.tsv",
        ichnos_summary:str = "summary_ichnos_runs.tsv",
        perf_summary:str = "summary_perf_runs.tsv",
        show: bool = False
    ):
    matplotlib.rc('text', usetex = True)

    hue = "Generation method"
    x_label = "Pipeline"
    y_label = "Energy consumption[Wh]"
    df = combine_summary_dataframes(run_folder, plugin_summary, measurement_summary, ichnos_summary, perf_summary, hue, x_label, y_label)

    ### MAIN PLOT ###
    fig, ax = plt.subplots(figsize=(12,6))
    ax = sns.barplot(x=x_label, y=y_label, hue=hue, data=df, ax=ax, errorbar=("pi", 95), capsize=0.1, estimator="median", err_kws={'linewidth': 1.5})

    pipelines = df[x_label].unique()
    generation_methods = df[hue].unique()

    #### INSET AXIS (ZOOM) ###
    inset_label = '\\verb|demo|'
    ax_inset = plot_inset_subplot(inset_label, df, x_label, y_label, hue=hue, ax=ax)


    # Collect the generated bars on the axis as BBoxes of their rectangles
    gen_i = 0
    bar_boxes = []
    pipeline_boxes = []
    for patch in ax.patches:
        if isinstance(patch, Rectangle) and patch.get_xy() != (0, 0):
            pipeline_boxes.append(patch.get_bbox())
        if len(pipeline_boxes) == len(pipelines):
            bar_boxes.append([generation_methods[gen_i]] + pipeline_boxes)
            pipeline_boxes = []
            gen_i += 1
    cols = [hue] + pipelines.tolist()
    bar_df = pd.DataFrame(bar_boxes, columns=cols).set_index(hue)


    ### PAIRWISE AVG Difference ###
    for pipeline in pipelines:
        pipeline_data = df[df[x_label] == pipeline]

        # Iterate over groupings (plugin -> measurements <- ichnos)
        for (i_comp, i_meas) in [(0, 1), (2, 1), (3,1)]:
            compared_method = generation_methods[i_comp]
            measurement_method = generation_methods[i_meas]

            comp_vals = pipeline_data[pipeline_data[hue] == compared_method].sort_values("timestamp")[y_label].values
            meas_vals = pipeline_data[pipeline_data[hue] == measurement_method].sort_values("timestamp")[y_label].values

            if len(comp_vals) == 0 or len(meas_vals) == 0:
                continue

            relative_diffs = [(y-x) / y for x, y in zip(comp_vals, meas_vals) if x != 0]
            percent_diff = np.mean(relative_diffs) * 100

            label = f"{percent_diff:+.0f}\\%"  

            compared_bar = bar_df[pipeline][compared_method]
            measured_bar = bar_df[pipeline][measurement_method]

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
                arrowprops=dict(arrowstyle='-|>', color='#838383', lw=1.25)
            )

            # Add pairwise average difference
            plot_ax.text(x_center, base_y_arrow + 0.025, label, ha='center', va='bottom', fontsize=11)
    
    y_max = df[y_label].max() * 1.05
    ax.set_ylim(0, y_max)
    ax.set_xlabel(x_label, labelpad=10)
    ax.set_ylabel(y_label, labelpad=10)
    plt.tight_layout()

    timestamp = datetime.now()
    figures_dir = join(run_folder, "..", "figures")
    if not os.path.isdir(figures_dir):
        os.makedirs(figures_dir)
    plt.savefig(join(figures_dir, f"summary_box_arrows_{timestamp}.png"), dpi=600)
    if show:
        plt.show()
