import os

import numpy as np
import pandas as pd

SUMMARY_FILES = {
    "RAPL": "summary_rapl_runs.tsv",
    "Wattmeter": "summary_wattmeter_runs.tsv",
    "Plugin": "summary_plugin_post_run_runs.tsv",
    "Session": "summary_session_post_run_runs.tsv",
    "Ichnos": "summary_ichnos_linear_runs.tsv",
    "Trace": "summary_execution_trace_runs.tsv",
}

MODEL_FILES = {
    "TDP": "summary_plugin_post_run_runs.tsv",
    "Linear fit": "summary_plugin_post_run_linear_fit_runs.tsv",
}


# ── Base loaders ───────────────────────────────────────────────────────────────


def _load_summary(
    version: str, machine: str, run: str, filename: str, exclude: list[str]
) -> pd.DataFrame:
    fp = os.path.abspath(
        os.path.join(
            "out", "measurements", machine, version, run, "summaries", filename
        )
    )
    if not os.path.isfile(fp):
        return pd.DataFrame()
    df = pd.read_csv(fp, sep="\t")
    if exclude:
        df = df[~df["pipeline"].isin(exclude)]
    df["machine"] = machine
    df["run"] = run
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df


def _load_summaries(
    version: str,
    machines: list[str],
    runs: list[str],
    filename: str,
    exclude: list[str],
) -> pd.DataFrame:
    """Load one summary file across all machines×runs, sort, and add 1-based replicate index."""
    frames = [
        _load_summary(version, machine, run, filename, exclude)
        for machine in machines
        for run in runs
    ]
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out = out.sort_values(["machine", "run", "pipeline", "timestamp"]).reset_index(
        drop=True
    )
    out["replicate"] = out.groupby(["machine", "run", "pipeline"]).cumcount() + 1
    return out


# ── Unified energy loader ──────────────────────────────────────────────────────


def load_all_energy_data(
    version: str,
    machines: list[str],
    runs: list[str],
    exclude_pipelines: list[str] | None = None,
) -> pd.DataFrame:
    """
    Single source of truth for all energy measurements.

    Returns a wide DataFrame with one row per (machine, run, pipeline, replicate) and columns::

        machine, run, pipeline, replicate, num_parallel,
        RAPL[Wh], RAPL_workflow[Wh], RAPL_baseline[Wh],
        Wattmeter[Wh], Wattmeter_workflow[Wh], Wattmeter_baseline[Wh],
        Plugin[Wh], Plugin_CPU[Wh], Plugin_memory[Wh],
        Session[Wh], Session_CPU[Wh], Session_memory[Wh],   (when available)
        Ichnos[Wh]                                           (when available)
    """
    if exclude_pipelines is None:
        exclude_pipelines = ["demo"]

    JOIN = ["machine", "run", "pipeline", "replicate"]

    rapl = _load_summaries(
        version, machines, runs, SUMMARY_FILES["RAPL"], exclude_pipelines
    )
    wm = _load_summaries(
        version, machines, runs, SUMMARY_FILES["Wattmeter"], exclude_pipelines
    )
    plug = _load_summaries(
        version, machines, runs, SUMMARY_FILES["Plugin"], exclude_pipelines
    )
    sess = _load_summaries(
        version, machines, runs, SUMMARY_FILES["Session"], exclude_pipelines
    )
    ichn = _load_summaries(
        version, machines, runs, SUMMARY_FILES["Ichnos"], exclude_pipelines
    )

    if plug.empty:
        return pd.DataFrame()

    if rapl.empty:
        rapl_ref = pd.DataFrame(
            columns=JOIN + ["RAPL[Wh]", "RAPL_workflow[Wh]", "RAPL_baseline[Wh]"]
        )
    else:
        rapl_ref = (
            rapl[
                JOIN
                + [
                    "num_parallel",
                    "total_energy_consumption[Wh]",
                    "energy_consumption[Wh]",
                ]
            ]
            .rename(
                columns={
                    "total_energy_consumption[Wh]": "RAPL[Wh]",
                    "energy_consumption[Wh]": "RAPL_workflow[Wh]",
                }
            )
            .copy()
        )
        rapl_ref["RAPL_baseline[Wh]"] = (
            rapl_ref["RAPL[Wh]"] - rapl_ref["RAPL_workflow[Wh]"]
        )

    for wf_col, total_col, out_wf, out_baseline in [
        (
            "energy_consumption cores[Wh]",
            "total_energy_consumption cores[Wh]",
            "RAPL_CPU_workflow[Wh]",
            "RAPL_CPU_baseline[Wh]",
        ),
        (
            "energy_consumption memory[Wh]",
            "total_energy_consumption memory[Wh]",
            "RAPL_memory_workflow[Wh]",
            "RAPL_memory_baseline[Wh]",
        ),
    ]:
        if wf_col in rapl.columns and total_col in rapl.columns:
            rapl_ref[out_wf] = rapl[wf_col]
            rapl_ref[out_baseline] = rapl[total_col] - rapl[wf_col]

    if wm.empty:
        wm_ref = pd.DataFrame(
            columns=JOIN
            + ["Wattmeter[Wh]", "Wattmeter_workflow[Wh]", "Wattmeter_baseline[Wh]"]
        )
    else:
        wm_ref = (
            wm[JOIN + ["total_energy_consumption[Wh]", "energy_consumption[Wh]"]]
            .rename(
                columns={
                    "total_energy_consumption[Wh]": "Wattmeter[Wh]",
                    "energy_consumption[Wh]": "Wattmeter_workflow[Wh]",
                }
            )
            .copy()
        )
        wm_ref["Wattmeter_baseline[Wh]"] = (
            wm_ref["Wattmeter[Wh]"] - wm_ref["Wattmeter_workflow[Wh]"]
        )

    plug_cols = JOIN + ["total_energy_consumption[Wh]", "energy_consumption CPU[Wh]"]
    if "energy_consumption memory[Wh]" in plug.columns:
        plug_cols.append("energy_consumption memory[Wh]")
    plug_ref = plug[plug_cols].rename(
        columns={
            "total_energy_consumption[Wh]": "Plugin[Wh]",
            "energy_consumption CPU[Wh]": "Plugin_CPU[Wh]",
            "energy_consumption memory[Wh]": "Plugin_memory[Wh]",
        }
    )

    merged = plug_ref.merge(rapl_ref, on=JOIN, how="left").merge(
        wm_ref, on=JOIN, how="left"
    )

    if not sess.empty and "energy_consumption CPU[Wh]" in sess.columns:
        sess_cols = JOIN + ["energy_consumption[Wh]", "energy_consumption CPU[Wh]"]
        if "energy_consumption memory[Wh]" in sess.columns:
            sess_cols.append("energy_consumption memory[Wh]")
        sess_ref = sess[sess_cols].rename(
            columns={
                "energy_consumption[Wh]": "Session[Wh]",
                "energy_consumption CPU[Wh]": "Session_CPU[Wh]",
                "energy_consumption memory[Wh]": "Session_memory[Wh]",
            }
        )
        merged = merged.merge(sess_ref, on=JOIN, how="left")

    if not ichn.empty:
        ichn_ref = ichn[JOIN + ["total_energy_consumption[Wh]"]].rename(
            columns={
                "total_energy_consumption[Wh]": "Ichnos[Wh]",
            }
        )
        merged = merged.merge(ichn_ref, on=JOIN, how="left")

    return merged


# ── Model comparison loader ────────────────────────────────────────────────────


def load_model_comparison_data(
    version: str,
    machines: list[str],
    runs: list[str],
    exclude_pipelines: list[str] | None = None,
    pipeline_order: list[str] | None = None,
) -> pd.DataFrame:
    """
    Load Plugin post-run data for all power models merged with RAPL and Wattmeter references.

    Returns a long DataFrame with one row per (machine, run, pipeline, replicate, model)
    and columns including Plugin[Wh], Plugin_CPU[Wh], RAPL[Wh], Wattmeter[Wh],
    error_vs_rapl[%], error_vs_wattmeter[%].
    """
    if exclude_pipelines is None:
        exclude_pipelines = ["demo"]
    if pipeline_order is None:
        pipeline_order = ["detaxizer", "taxprofiler", "rnaseq"]

    JOIN = ["machine", "run", "pipeline", "replicate"]

    rapl = _load_summaries(
        version, machines, runs, SUMMARY_FILES["RAPL"], exclude_pipelines
    )
    wm = _load_summaries(
        version, machines, runs, SUMMARY_FILES["Wattmeter"], exclude_pipelines
    )

    rapl_ref = (
        rapl[JOIN + ["total_energy_consumption[Wh]"]]
        .rename(columns={"total_energy_consumption[Wh]": "RAPL[Wh]"})
        .copy()
    )
    if "total_energy_consumption memory[Wh]" in rapl.columns:
        rapl_ref["RAPL_memory[Wh]"] = rapl["total_energy_consumption memory[Wh]"].values
        rapl_ref["RAPL_combined[Wh]"] = (
            rapl_ref["RAPL[Wh]"] + rapl_ref["RAPL_memory[Wh]"]
        )
    if "energy_consumption[Wh]" in rapl.columns:
        rapl_ref["RAPL_workflow[Wh]"] = rapl["energy_consumption[Wh]"].values
    wm_ref = wm[
        JOIN + ["total_energy_consumption[Wh]", "energy_consumption[Wh]"]
    ].rename(
        columns={
            "total_energy_consumption[Wh]": "Wattmeter[Wh]",
            "energy_consumption[Wh]": "Wattmeter_workflow[Wh]",
        }
    )

    ICHNOS_FILES = {
        "Ichnos (baseline)": "summary_ichnos_baseline_runs.tsv",
        "Ichnos (min-max)": "summary_ichnos_minmax_runs.tsv",
        "Ichnos (linear)": "summary_ichnos_linear_runs.tsv",
    }

    model_frames = []
    for model_name, filename in {**MODEL_FILES, **ICHNOS_FILES}.items():
        df = _load_summaries(version, machines, runs, filename, exclude_pipelines)
        if not df.empty:
            df["model"] = model_name
            model_frames.append(df)
    if not model_frames:
        return pd.DataFrame()

    model_df = pd.concat(model_frames, ignore_index=True)
    model_df = model_df[model_df["pipeline"].isin(pipeline_order)].copy()

    cols = JOIN + ["model", "total_energy_consumption[Wh]"]
    for optional in [
        "energy_consumption CPU[Wh]",
        "energy_consumption memory[Wh]",
        "runtime[s]",
    ]:
        if optional in model_df.columns:
            cols.append(optional)

    acc = (
        model_df[cols]
        .rename(
            columns={
                "total_energy_consumption[Wh]": "Plugin[Wh]",
                "energy_consumption CPU[Wh]": "Plugin_CPU[Wh]",
                "energy_consumption memory[Wh]": "Plugin_memory[Wh]",
            }
        )
        .merge(rapl_ref, on=JOIN, how="left")
        .merge(wm_ref, on=JOIN, how="left")
    )

    # Derive RAPL baseline from the RAPL summary:
    #   RAPL_workflow[Wh] = energy_consumption[Wh] (background-subtracted from RAPL summary)
    #   RAPL_baseline[Wh] = RAPL[Wh] - RAPL_workflow[Wh]
    if "RAPL_workflow[Wh]" in acc.columns:
        acc["RAPL_baseline[Wh]"] = acc["RAPL[Wh]"] - acc["RAPL_workflow[Wh]"]

    if "runtime[s]" in acc.columns:
        acc["runtime[h]"] = acc["runtime[s]"] / 3600

    e = acc["Plugin[Wh]"]
    acc["error_vs_rapl[%]"] = 100 * (e - acc["RAPL[Wh]"]) / acc["RAPL[Wh]"]
    acc["error_vs_wattmeter[%]"] = (
        100 * (e - acc["Wattmeter[Wh]"]) / acc["Wattmeter[Wh]"]
    )
    acc["error_vs_wm_workflow[%]"] = (
        100 * (e - acc["Wattmeter_workflow[Wh]"]) / acc["Wattmeter_workflow[Wh]"]
    )
    acc["error_vs_wm_total[%]"] = (
        100 * (e - acc["Wattmeter[Wh]"]) / acc["Wattmeter[Wh]"]
    )
    if "RAPL_combined[Wh]" in acc.columns:
        acc["error_vs_rapl_combined[%]"] = (
            100 * (e - acc["RAPL_combined[Wh]"]) / acc["RAPL_combined[Wh]"]
        )

    if "Plugin_CPU[Wh]" in acc.columns:
        cpu = acc["Plugin_CPU[Wh]"]
        acc["cpu_error_vs_wattmeter[%]"] = (
            100 * (cpu - acc["Wattmeter[Wh]"]) / acc["Wattmeter[Wh]"]
        )

    if "Plugin_memory[Wh]" in acc.columns:
        mem = acc["Plugin_memory[Wh]"]
        acc["mem_contribution_vs_rapl[%]"] = 100 * mem / acc["RAPL[Wh]"]
        acc["mem_contribution_vs_wattmeter[%]"] = 100 * mem / acc["Wattmeter[Wh]"]

    all_model_names = list(MODEL_FILES.keys()) + list(ICHNOS_FILES.keys())
    acc["pipeline"] = pd.Categorical(
        acc["pipeline"],
        categories=[p for p in pipeline_order if p in acc["pipeline"].unique()],
        ordered=True,
    )
    acc["model"] = pd.Categorical(
        acc["model"],
        categories=[m for m in all_model_names if m in acc["model"].unique()],
        ordered=True,
    )

    return acc


# ── Error analysis ─────────────────────────────────────────────────────────────


def trial_level_errors(
    df: pd.DataFrame,
    ref_cols: dict | None = None,
) -> pd.DataFrame:
    """
    Compute per-trial percentage errors for Plugin, Plugin_CPU, and Ichnos.

    Takes the output of ``load_all_energy_data``.

    Parameters
    ----------
    ref_cols : dict mapping reference label → column name, e.g.
        ``{"Wattmeter (workflow)": "Wattmeter_workflow[Wh]",
           "Wattmeter (total)":    "Wattmeter[Wh]"}``
        Defaults to those two Wattmeter references.

    Returns a long DataFrame with columns::

        machine, run, pipeline, replicate, num_parallel,
        method, reference, signed_error, abs_error
    """
    if ref_cols is None:
        ref_cols = {
            "Wattmeter (workflow)": "Wattmeter_workflow[Wh]",
            "Wattmeter (total)": "Wattmeter[Wh]",
        }

    estimate_cols = {
        "Plugin": "Plugin[Wh]",
        "Plugin_CPU": "Plugin_CPU[Wh]",
        "Ichnos": "Ichnos[Wh]",
    }
    rows = []
    for _, trial in df.iterrows():
        refs = {
            name: trial[col]
            for name, col in ref_cols.items()
            if col in trial.index and not pd.isna(trial[col]) and trial[col] > 0
        }
        if not refs:
            continue

        for method, col in estimate_cols.items():
            if col not in trial.index:
                continue
            est = trial[col]
            if pd.isna(est) or est <= 0:
                continue

            for ref_name, ref_val in refs.items():
                signed_error = (est - ref_val) / ref_val
                rows.append(
                    {
                        "machine": trial["machine"],
                        "run": trial["run"],
                        "pipeline": trial["pipeline"],
                        "replicate": trial["replicate"],
                        "num_parallel": trial["num_parallel"],
                        "method": method,
                        "reference": ref_name,
                        "signed_error": signed_error,
                        "abs_error": abs(signed_error),
                    }
                )

    return pd.DataFrame(rows)


def compute_accuracy_metrics(error_df: pd.DataFrame) -> pd.DataFrame:
    """
    Aggregate trial-level errors into per (method, pipeline, run, machine) metrics.

    Adds one MPE/MAPE/std_PE column triplet per distinct value found in
    ``error_df["reference"]`` (e.g. "Wattmeter (workflow)" -> "MPE_Wattmeter (workflow)[%]").

    Returns a DataFrame with columns::

        method, pipeline, run, num_parallel, machine, n_trials,
        MPE_<reference>[%], MAPE_<reference>[%], std_PE_<reference>[%]  (per reference)
    """
    references = error_df["reference"].unique()
    rows = []
    for (method, pipeline, run, num_parallel, machine), grp in error_df.groupby(
        ["method", "pipeline", "run", "num_parallel", "machine"]
    ):
        row = {
            "method": method,
            "pipeline": pipeline,
            "run": run,
            "num_parallel": num_parallel,
            "machine": machine,
            "n_trials": grp["replicate"].nunique(),
        }
        for ref in references:
            errs = grp[grp["reference"] == ref]["signed_error"].values
            if len(errs) == 0:
                continue
            row[f"MPE_{ref}[%]"] = float(np.mean(errs)) * 100
            row[f"MAPE_{ref}[%]"] = float(np.mean(np.abs(errs))) * 100
            row[f"std_PE_{ref}[%]"] = (
                float(np.std(errs, ddof=1)) * 100 if len(errs) > 1 else 0.0
            )
        rows.append(row)

    return pd.DataFrame(rows)


def load_execution_traces(
    version: str,
    machines: list[str],
    runs: list[str],
    exclude_pipelines: list[str] | None = None,
) -> pd.DataFrame:
    """
    Load per-run execution trace summaries (CPU, memory, I/O).

    Returns a DataFrame with one row per (machine, run, pipeline, replicate) and columns::

        cpu_time[CPUh], cpu_usage_time[CPUh], mem_time[GBh], peak_rss_time[GBh],
        cpus_concurrent, cpu_usage_concurrent[CPUs], memory_concurrent[GB], peak_rss_concurrent[GB],
        read[GB], write[GB]
    """
    if exclude_pipelines is None:
        exclude_pipelines = ["demo"]
    return _load_summaries(
        version, machines, runs, SUMMARY_FILES["Trace"], exclude_pipelines
    )


def load_raw_execution_traces(
    version: str,
    machines: list[str],
    runs: list[str],
    pipelines: list[str] | None = None,
    exclude_pipelines: list[str] | None = None,
) -> pd.DataFrame:
    """
    Load raw per-task Nextflow execution trace data from the original .txt files.

    Returns one row per task with columns from the trace file plus:
        machine, run, pipeline, replicate

    Timestamps (start, complete) are in milliseconds since epoch.
    Replicates are assigned 1-based by sorting trace filenames (= chronological order).
    """
    if exclude_pipelines is None:
        exclude_pipelines = ["demo"]

    frames = []
    for machine in machines:
        for run in runs:
            pipeline_base = os.path.abspath(
                os.path.join("out", "measurements", machine, version, run, "pipelines")
            )
            if not os.path.isdir(pipeline_base):
                continue
            for pipe in sorted(os.listdir(pipeline_base)):
                if pipe in exclude_pipelines:
                    continue
                if pipelines is not None and pipe not in pipelines:
                    continue
                pipe_path = os.path.join(pipeline_base, pipe)
                if not os.path.isdir(pipe_path):
                    continue
                trace_files = sorted(
                    f
                    for f in os.listdir(pipe_path)
                    if f.startswith("execution_trace_") and f.endswith(".txt")
                )
                for rep, fname in enumerate(trace_files, start=1):
                    df = pd.read_csv(os.path.join(pipe_path, fname))
                    df["machine"] = machine
                    df["run"] = run
                    df["pipeline"] = pipe
                    df["replicate"] = rep
                    frames.append(df)

    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)
