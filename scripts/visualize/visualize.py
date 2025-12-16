import os
from os.path import join
from datetime import datetime

from matplotlib.axes import Axes
import matplotlib.patches as mpatches
import numpy as np
from numpy.polynomial import Polynomial
import pandas as pd

import matplotlib
import matplotlib.pyplot as plt
import seaborn as sns
from matplotlib.patches import Rectangle
from mpl_toolkits.axes_grid1.inset_locator import inset_axes, mark_inset
from scipy.ndimage import gaussian_filter1d

from scripts.summarize.summaries import scale_units

# Python evirons have problem on MacOS to catch LaTex path
os.environ["PATH"] = (os.environ["PATH"] + ":/Library/TeX/texbin")

# Set global Seaborn and Matplotlib style for the entire notebook
rc_params = {
    # 'xtick.color':'white', 'ytick.color':'white', 'axes.labelcolor': 'white', 'axes.titlecolor': 'white', 'figure.facecolor': '#00000000',
    'font.size': 14, "axes.titlesize": 18, "axes.labelsize": 14, "axes.titleweight": "bold", 
}
sns.set_theme(palette="Set2", color_codes=True, rc=rc_params)
plt.rcParams.update( rc_params )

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

    fig, ax = plt.subplots(figsize=(18, 9))
    for i, df in enumerate(dfs):
        ax.plot(
            df["index"] / 2, df["power_W"], alpha=0.5, linewidth=1, label=f"Run {i+1}"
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
        custom_function = None
    ):
    for machine, fits in machine_fits.items():
        turbostress_df = pd.DataFrame()
        turbostress_files = [join(turbostress_path, filename) for filename in os.listdir(turbostress_path) if filename.startswith(f"ts-{machine}")]
        for i, file_path in enumerate(turbostress_files):
            df = pd.read_csv(file_path)
            df = df[df["test"] == "CPUStress"]
            df["Replicate"] = f"{machine} {i}"
            turbostress_df = pd.concat([turbostress_df, df])
        turbostress_df = turbostress_df.reset_index()
        turbostress_df["load"] = turbostress_df["load"].astype(int)

        turbostress_df = turbostress_df.sort_values("load")


        # Convert to 1D Array
        X = turbostress_df.get("load").to_numpy() # type: ignore
        y = turbostress_df.get("PkgWatt").to_numpy() # type: ignore

        # Fit polynomial function
        poly = Polynomial.fit(X, y, degree)
        y_fit = poly(X)
        plt.plot(X, y_fit, color="red", label=f"Fit of degree {degree}")

        # Plot Ichnos fit
        coefficients = fits["ichnos"]
        coefficients.reverse()
        poly = Polynomial(coefficients)
        y_coeff = poly(X)
        plt.plot(X, y_coeff, label="Ichnos fit")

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
def combine_summary_dataframes(paths: list[str]) -> pd.DataFrame|None:
    # Read all dataframes
    dfs: list[pd.DataFrame] = []
    for path in paths:
        if not os.path.isfile(path):
            print(path)
            return None
        else:
            df = pd.read_csv(path, sep="\t")
            dfs.append(df)

    # Concatenate
    df = pd.concat(dfs)

    # Rename columns and types
    df["pipeline"] = df["pipeline"].apply(lambda x: f"\\verb|{x}|")
    df.columns = [col[0].capitalize() + " ".join(col.split("_"))[1:] for col in df.columns]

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
    ymax = df_inset[y_label].max() * 1.175
    ax_inset.set_ylim(ymin, ymax)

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
        wattmeter_summary: str = "summary_wattmeter_runs.tsv",
        ichnos_summary:str = "summary_ichnos_linear_runs.tsv",
        rapl_summary:str = "summary_rapl_runs.tsv",
        arrow_tuples: list[tuple[str, str]] = [("nf-co2footprint (linear TDP)", "Watt-Meter"), ("Ichnos (linear fit)", "Watt-Meter")],
        show: bool = False
    ):
    matplotlib.rc('text', usetex = True)

    hue = "Generation method"
    x_label = "Pipeline"
    y_label = "Total energy consumption[Wh]"
    background_adjusted_col = "Energy consumption[Wh]"
    cpu_col = "Energy consumption CPU[Wh]"
    mem_col = "Energy consumption memory[Wh]"

    df = combine_summary_dataframes([join(run_folder, summary) for summary in [plugin_summary, wattmeter_summary, ichnos_summary, rapl_summary]])
    if df is None:
        print("Aborting plot because at least one summary dataframe is missing.")
        return None

    pipelines = df[x_label].unique()
    generation_methods = df[hue].unique()

    ### MAIN PLOT ###
    fig, ax = plt.subplots(figsize=(12,6))
    ax = sns.barplot(x=x_label, y=y_label, hue=hue, data=df, ax=ax, errorbar=("pi", 95), capsize=0.1, err_kws={'linewidth': 1.5})
    
    #### INSET AXIS (ZOOM) ###
    inset_label = '\\verb|demo|'
    ax_inset = plot_inset_subplot(inset_label, df, x_label, y_label, hue=hue, ax=ax)

    # Collect the generated bars on the axis as BBoxes of their rectangles
    gen_i = 0
    bar_boxes = []
    pipeline_boxes = []
    for patch in ax.patches:
        if isinstance(patch, Rectangle) and patch.get_xy() != (0, 0) and patch.get_alpha() is None:
            pipeline_boxes.append(patch)
        if len(pipeline_boxes) == len(pipelines):
            bar_boxes.append([generation_methods[gen_i]] + pipeline_boxes)
            pipeline_boxes = []
            gen_i += 1
    cols = [hue] + pipelines.tolist()
    bar_df = pd.DataFrame(bar_boxes, columns=cols).set_index(hue)

    ### DEFINE CPU/MEMORY Overlay ###
    # compute medians per (generation, pipeline)
    cpu_medians = {}
    mem_medians = {}
    for gen_method in generation_methods:
        for p in pipelines:
            subset = df[(df[x_label] == p) & (df[hue] == gen_method)]
            cpu_medians[(gen_method, p)] = 0.0 if subset.empty or subset[cpu_col].isna().all(axis=None) else float(np.nanmedian(subset[cpu_col]))
            mem_medians[(gen_method, p)] = 0.0 if subset.empty or subset[mem_col].isna().all(axis=None) else float(np.nanmedian(subset[mem_col]))    

    # iterate the bar_df (index is generation method; columns are pipelines)
    for gen_method, row in bar_df.iterrows():
        for p in pipelines:
            patch = row[p]
            bbox = patch.get_bbox()

            # compute rectangle position/width in data coordinates
            x0 = bbox.x0
            x1 = bbox.x1
            width =  x1 - x0
            center = x0 + width/2
            facecolor = patch.get_facecolor()

            cpu_h = cpu_medians.get((gen_method, p), 0.0)
            mem_h = mem_medians.get((gen_method, p), 0.0)

            # choose which axis to draw on (inset or main)
            # if you want the inset to also show hatch overlays for its pipeline, check
            target_ax = ax_inset if p == inset_label else ax

            # Add background bar
            background_adjusted = df[(df[x_label] == p) & (df[hue] == gen_method)][background_adjusted_col]
            background_adjusted_median = background_adjusted.median()
            background_adjusted_lower = background_adjusted.quantile(0.025)
            background_adjusted_upper = background_adjusted.quantile(0.975)
            background_adjusted = background_adjusted.values
            assert isinstance(background_adjusted, np.ndarray)

            target_ax.bar(center, background_adjusted_median, width, facecolor=facecolor)
            target_ax.errorbar(
                center, background_adjusted_median,
                [[background_adjusted_median - background_adjusted_lower], [background_adjusted_upper - background_adjusted_median]],
                capsize=2, linewidth=1.5, color="grey"
            )

            # Draw CPU rectangle (bottom at 0)
            if cpu_h > 0:
                cpu_rect = Rectangle((x0, 0.0), width, cpu_h, facecolor='none', edgecolor="black", linewidth=0.1, alpha=0.15, hatch="//", zorder=5, transform=target_ax.transData)
                target_ax.add_patch(cpu_rect)

            # Draw Memory rectangle (bottom at cpu_h)
            if mem_h > 0:
                mem_rect = Rectangle((x0, cpu_h), width, mem_h, facecolor='none', edgecolor="black", linewidth=0.1, alpha=0.15, hatch="\\\\", zorder=6, transform=target_ax.transData)
                target_ax.add_patch(mem_rect)

    ### PAIRWISE AVG Difference ###
    for pipeline in pipelines:
        pipeline_data = df[df[x_label] == pipeline]

        # Iterate over groupings (plugin -> measurements <- ichnos)
        for compared_method, measurement_method in arrow_tuples:
            comp_vals = pipeline_data[pipeline_data[hue] == compared_method].sort_values("Timestamp")[y_label].values
            meas_vals = pipeline_data[pipeline_data[hue] == measurement_method].sort_values("Timestamp")[y_label].values

            if len(comp_vals) == 0 or len(meas_vals) == 0:
                continue

            relative_diffs = [(y-x) / y for x, y in zip(comp_vals, meas_vals) if x != 0]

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
                arrowprops=dict(arrowstyle='-|>', color='#838383', lw=1.25)
            )

            # Add pairwise average difference
            plot_ax.text(x_center, base_y_arrow + 0.025, label, ha='center', va='bottom', fontsize=11)
    
    # Legend
    cpu_patch = mpatches.Patch(
        facecolor='none',        # transparent
        edgecolor='black',
        hatch='///',
        label='CPU energy',
        alpha=0.25
    )

    mem_patch = mpatches.Patch(
        facecolor='none',
        edgecolor='black',
        hatch='\\\\\\',
        label='Memory energy',
        alpha=0.25
    )
    handles, labels = ax.get_legend_handles_labels()

    # Append CPU/memory handles AFTER hue-related ones
    handles.extend([cpu_patch, mem_patch])
    labels.extend(['CPU energy', 'Memory energy'])

    ax.legend(handles, labels, title=hue)
    y_max = df[y_label].max() * 1.05
    ax.set_ylim(0, y_max)
    ax.set_xlabel(x_label, labelpad=10)
    ax.set_ylabel(y_label, labelpad=10)
    plt.tight_layout()

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    figures_dir = join(run_folder, "..", "figures")
    if not os.path.isdir(figures_dir):
        os.makedirs(figures_dir)
    plt.savefig(join(figures_dir, f"summary_box_arrows_{timestamp}.png"), dpi=600)
    if show:
        plt.show()


def plot_trace_box(
        pipeline_folder: str,
        show: bool = False
    ):
    matplotlib.rc('text', usetex = True)

    x_label = "name"
    y_label = "Energy consumption[Wh]"
    cpu_col = "Energy consumption CPU[Wh]"
    mem_col = "Energy consumption memory[Wh]"

    dfs = []
    for file in os.listdir(pipeline_folder):
        if file.startswith("co2footprint_trace"):
            trace_file = join(pipeline_folder, file)
            df = pd.read_csv(trace_file, sep="\t")
            df = df.rename(columns={"rawEnergyProcessor": cpu_col, "rawEnergyMemory": mem_col})
            df[mem_col] = df[mem_col].apply(lambda x: scale_units(x, None, "Wh", ""))
            df[cpu_col] = df[cpu_col].apply(lambda x: scale_units(x, None, "Wh", ""))


            df = df.groupby(x_label).sum()
            df = df.reset_index()
            df[x_label] = [f"{row[x_label].split(":")[-1]}" for i, row in df.iterrows()] #  - {row['task_id']}

            df = df[[x_label, cpu_col, mem_col]]
            df[y_label] = df[cpu_col] + df[mem_col]

            dfs.append(df)

    df = pd.concat(dfs)
    df.groupby(x_label).mean()

    df = df[df[y_label] > 1.0]

    names = df[x_label].unique()

    ### MAIN PLOT ###
    fig, ax = plt.subplots(figsize=(18,9))
    ax = sns.barplot(x=x_label, y=y_label, data=df, ax=ax, errorbar=("pi", 95), capsize=0.1, err_kws={'linewidth': 1.5})
    
    # Collect the generated bars on the axis as BBoxes of their rectangles
    bar_boxes = {}
    name_i = 0
    for patch in ax.patches:
        if isinstance(patch, Rectangle) and patch.get_xy() != (0, 0) and patch.get_alpha() is None:
            bar_boxes[names[name_i]] = patch.get_bbox()
            name_i += 1

    ### DEFINE CPU/MEMORY Overlay ###
    # compute medians per (generation, pipeline)
    cpu_medians = {}
    mem_medians = {}
    for name in names:
        subset = df[(df[x_label] == name)]
        cpu_medians[name] = 0.0 if subset.empty or subset[cpu_col].isna().all(axis=None) else float(np.nanmedian(subset[cpu_col]))
        mem_medians[name] = 0.0 if subset.empty or subset[mem_col].isna().all(axis=None) else float(np.nanmedian(subset[mem_col]))    

    # iterate the bar_df (index is generation method; columns are pipelines)
    for name, bbox in bar_boxes.items():
        # compute rectangle position/width in data coordinates
        x0 = bbox.x0
        width = bbox.x1 - bbox.x0

        cpu_h = cpu_medians.get(name, 0.0)
        mem_h = mem_medians.get(name, 0.0)

        # Draw CPU rectangle (bottom at 0)
        if cpu_h > 0:
            cpu_rect = Rectangle((x0, 0.0), width, cpu_h, facecolor='none', edgecolor="black", linewidth=0.1, alpha=0.15, hatch="//", zorder=5, transform=ax.transData)
            ax.add_patch(cpu_rect)

        # Draw Memory rectangle (bottom at cpu_h)
        if mem_h > 0:
            mem_rect = Rectangle((x0, cpu_h), width, mem_h, facecolor='none', edgecolor="black", linewidth=0.1, alpha=0.15, hatch="\\\\", zorder=6, transform=ax.transData)
            ax.add_patch(mem_rect)
    
    # Legend
    cpu_patch = mpatches.Patch(
        facecolor='none',        # transparent
        edgecolor='black',
        hatch='///',
        label='CPU energy',
        alpha=0.25
    )

    mem_patch = mpatches.Patch(
        facecolor='none',
        edgecolor='black',
        hatch='\\\\\\',
        label='Memory energy',
        alpha=0.25
    )
    handles, labels = ax.get_legend_handles_labels()

    # Append CPU/memory handles AFTER hue-related ones
    handles.extend([cpu_patch, mem_patch])
    labels.extend(['CPU energy', 'Memory energy'])

    y_max = df[y_label].max() * 1.05
    ax.set_ylim(0, y_max)
    ax.set_xlabel(x_label, labelpad=10)
    ax.set_ylabel(y_label, labelpad=10)
    plt.xticks(ha='right', size = 8, rotation=45)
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
        summary = "summary_wattmeter_runs.tsv",
        figures_dir: str|None = None,
        show: bool = False
    ):
    matplotlib.rc('text', usetex = True)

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
        print("Aborting plot because at least one summary dataframe is missing.")
        return None

    pipelines = df[x_label].unique()
    hues = df[hue].unique()

    ### MAIN PLOT ###
    fig, ax = plt.subplots(figsize=(12,6))
    ax = sns.barplot(x=x_label, y=y_label, hue=hue, data=df, ax=ax, errorbar=("pi", 95), capsize=0.1, err_kws={'linewidth': 1.5})
    
    #### INSET AXIS (ZOOM) ###
    inset_label = '\\verb|demo|'
    ax_inset = plot_inset_subplot(inset_label, df, x_label, y_label, hue=hue, ax=ax)

    # Collect the generated bars on the axis as BBoxes of their rectangles
    hue_i = 0
    bar_boxes = []
    pipeline_boxes = []
    for patch in ax.patches:
        if isinstance(patch, Rectangle) and patch.get_xy() != (0, 0) and patch.get_alpha() is None:
            pipeline_boxes.append(patch)
        if len(pipeline_boxes) == len(pipelines):
            bar_boxes.append([hues[hue_i]] + pipeline_boxes)
            pipeline_boxes = []
            hue_i += 1
    cols = [hue] + pipelines.tolist()
    bar_df = pd.DataFrame(bar_boxes, columns=cols).set_index(hue)

    if cpu_col in df.columns or mem_col in df.columns:
        ### DEFINE CPU/MEMORY Overlay ###
        # compute medians per (generation, pipeline)
        cpu_medians = {}
        mem_medians = {}
        for hue_val in hues:
            for p in pipelines:
                subset = df[(df[x_label] == p) & (df[hue] == hue_val)]
                cpu_medians[(hue_val, p)] = 0.0 if subset.empty or subset[cpu_col].isna().all(axis=None) else float(np.nanmedian(subset[cpu_col]))
                mem_medians[(hue_val, p)] = 0.0 if subset.empty or subset[mem_col].isna().all(axis=None) else float(np.nanmedian(subset[mem_col]))    

        # iterate the bar_df (index is generation method; columns are pipelines)
        for hue_val, row in bar_df.iterrows():
            for p in pipelines:
                patch = row[p]
                bbox = patch.get_bbox()

                # compute rectangle position/width in data coordinates
                x0 = bbox.x0
                x1 = bbox.x1
                width =  x1 - x0
                center = x0 + width/2
                facecolor = patch.get_facecolor()

                cpu_h = cpu_medians.get((hue_val, p), 0.0)
                mem_h = mem_medians.get((hue_val, p), 0.0)

                # choose which axis to draw on (inset or main)
                # if you want the inset to also show hatch overlays for its pipeline, check
                target_ax = ax_inset if p == inset_label else ax

                # Add background bar
                background_adjusted = df[(df[x_label] == p) & (df[hue] == hue_val)][background_adjusted_col]
                background_adjusted_median = background_adjusted.median()
                background_adjusted_lower = background_adjusted.quantile(0.025)
                background_adjusted_upper = background_adjusted.quantile(0.975)
                background_adjusted = background_adjusted.values
                assert isinstance(background_adjusted, np.ndarray)

                target_ax.bar(center, background_adjusted_median, width, facecolor=facecolor)
                target_ax.errorbar(
                    center, background_adjusted_median,
                    [[background_adjusted_median - background_adjusted_lower], [background_adjusted_upper - background_adjusted_median]],
                    capsize=2, linewidth=1.5, color="grey"
                )

                # Draw CPU rectangle (bottom at 0)
                if cpu_h > 0:
                    cpu_rect = Rectangle((x0, 0.0), width, cpu_h, facecolor='none', edgecolor="black", linewidth=0.1, alpha=0.15, hatch="//", zorder=5, transform=target_ax.transData)
                    target_ax.add_patch(cpu_rect)

                # Draw Memory rectangle (bottom at cpu_h)
                if mem_h > 0:
                    mem_rect = Rectangle((x0, cpu_h), width, mem_h, facecolor='none', edgecolor="black", linewidth=0.1, alpha=0.15, hatch="\\\\", zorder=6, transform=target_ax.transData)
                    target_ax.add_patch(mem_rect)
        
        # Legend
        cpu_patch = mpatches.Patch(
            facecolor='none',        # transparent
            edgecolor='black',
            hatch='///',
            label='CPU energy',
            alpha=0.25
        )

        mem_patch = mpatches.Patch(
            facecolor='none',
            edgecolor='black',
            hatch='\\\\\\',
            label='Memory energy',
            alpha=0.25
        )
        handles, labels = ax.get_legend_handles_labels()

        # Append CPU/memory handles AFTER hue-related ones
        handles.extend([cpu_patch, mem_patch])
        labels.extend(['CPU energy', 'Memory energy'])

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
        plt.savefig(join(figures_dir, f"summary_box_arrows_{timestamp}.png"), dpi=600)
    if show:
        plt.show()


def plot_plugin_impact(
        version_path: str,
        runs: list[str] = ["standard", "without-plugin"],
        summary = "summary_wattmeter_runs.tsv",
        figures_dir: str|None = None,
        show: bool = False
    ):
    matplotlib.rc('text', usetex = True)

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
        print("Aborting plot because at least one summary dataframe is missing.")
        return None

    x_labels = df[x_label].unique()
    hues = df[hue].unique()

    ### MAIN PLOT ###
    fig, ax = plt.subplots(figsize=(12,6))
    ax = sns.barplot(x=x_label, y=y_label, hue=hue, data=df, ax=ax, errorbar=("pi", 95), capsize=0.1, err_kws={'linewidth': 1.5})
    
    #### INSET AXIS (ZOOM) ###
    inset_label = '\\verb|demo|'
    ax_inset = plot_inset_subplot(inset_label, df, x_label, y_label, hue=hue, ax=ax)

    # Collect the generated bars on the axis as BBoxes of their rectangles
    hue_i = 0
    bar_boxes = []
    pipeline_boxes = []
    for patch in ax.patches:
        if isinstance(patch, Rectangle) and patch.get_xy() != (0, 0) and patch.get_alpha() is None:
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
                cpu_medians[(hue_val, x_l)] = 0.0 if subset.empty or subset[cpu_col].isna().all(axis=None) else float(np.nanmedian(subset[cpu_col]))
                mem_medians[(hue_val, x_l)] = 0.0 if subset.empty or subset[mem_col].isna().all(axis=None) else float(np.nanmedian(subset[mem_col]))    

        # iterate the bar_df (index is generation method; columns are pipelines)
        for hue_val, row in bar_df.iterrows():
            for x_l in x_labels:
                patch = row[x_l]
                bbox = patch.get_bbox()

                # compute rectangle position/width in data coordinates
                x0 = bbox.x0
                x1 = bbox.x1
                width =  x1 - x0
                center = x0 + width/2
                facecolor = patch.get_facecolor()

                cpu_h = cpu_medians.get((hue_val, x_l), 0.0)
                mem_h = mem_medians.get((hue_val, x_l), 0.0)

                # choose which axis to draw on (inset or main)
                # if you want the inset to also show hatch overlays for its pipeline, check
                target_ax = ax_inset if x_l == inset_label else ax

                # Add background bar
                background_adjusted = df[(df[x_label] == x_l) & (df[hue] == hue_val)][background_adjusted_col]
                background_adjusted_median = background_adjusted.median()
                background_adjusted_lower = background_adjusted.quantile(0.025)
                background_adjusted_upper = background_adjusted.quantile(0.975)
                background_adjusted = background_adjusted.values
                assert isinstance(background_adjusted, np.ndarray)

                target_ax.bar(center, background_adjusted_median, width, facecolor=facecolor)
                target_ax.errorbar(
                    center, background_adjusted_median,
                    [[background_adjusted_median - background_adjusted_lower], [background_adjusted_upper - background_adjusted_median]],
                    capsize=2, linewidth=1.5, color="grey"
                )

                # Draw CPU rectangle (bottom at 0)
                if cpu_h > 0:
                    cpu_rect = Rectangle((x0, 0.0), width, cpu_h, facecolor='none', edgecolor="black", linewidth=0.1, alpha=0.15, hatch="//", zorder=5, transform=target_ax.transData)
                    target_ax.add_patch(cpu_rect)

                # Draw Memory rectangle (bottom at cpu_h)
                if mem_h > 0:
                    mem_rect = Rectangle((x0, cpu_h), width, mem_h, facecolor='none', edgecolor="black", linewidth=0.1, alpha=0.15, hatch="\\\\", zorder=6, transform=target_ax.transData)
                    target_ax.add_patch(mem_rect)
        
        # Legend
        cpu_patch = mpatches.Patch(
            facecolor='none',        # transparent
            edgecolor='black',
            hatch='///',
            label='CPU energy',
            alpha=0.25
        )

        mem_patch = mpatches.Patch(
            facecolor='none',
            edgecolor='black',
            hatch='\\\\\\',
            label='Memory energy',
            alpha=0.25
        )
        handles, labels = ax.get_legend_handles_labels()

        # Append CPU/memory handles AFTER hue-related ones
        handles.extend([cpu_patch, mem_patch])
        labels.extend(['CPU energy', 'Memory energy'])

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
        plt.savefig(join(figures_dir, f"summary_box_arrows_{timestamp}.png"), dpi=600)
    if show:
        plt.show()
