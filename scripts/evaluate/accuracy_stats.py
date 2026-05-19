from pathlib import Path
import pandas as pd
import numpy as np
import os

METHOD_FILES = {
    "Wattmeter": "summary_wattmeter_runs.tsv",
    "RAPL": "summary_rapl_runs.tsv",
    "Plugin": "summary_plugin_post_run_runs.tsv",
    "Ichnos": "summary_ichnos_linear_runs.tsv",
}

METHODS = ["Wattmeter", "RAPL", "Plugin", "Plugin_CPU", "Plugin_memory", "Ichnos"]

ENERGY = "energy_consumption"
TOTAL_ENERGY = "total_energy_consumption"


def _load_method(version: str, machine: str, run: str, method: str, exclude: list[str]) -> pd.DataFrame:
    fp = os.path.abspath( os.path.join("out", "measurements", machine, version, run, "summaries", METHOD_FILES[method]) )
    if not os.path.isfile(fp):
        return pd.DataFrame()
    df = pd.read_csv(fp, sep="\t")
    if exclude:
        df = df[~df["pipeline"].isin(exclude)]
    df = df.sort_values(["pipeline", "timestamp"]).reset_index(drop=True)
    df["trial_index"] = df.groupby("pipeline").cumcount()
    df["run"] = run
    return df

def _split_first_underscore(s: str):
    split = s.split("_")
    s1 = split[0]
    s2 = "_".join(split[1:]) if len(split) > 1 else None
    return s1, s2

def _get_energy_str(suffix: str|None):
    energy = TOTAL_ENERGY if suffix is None else f"{ENERGY} {suffix}"
    return energy  + "[Wh]"


def load_and_merge_summaries(
    version: str,
    machines: list[str],
    runs: list[str],
    methods: list[str] = METHODS,
    exclude_pipelines: list[str] | None = None,
) -> pd.DataFrame:
    """
    Load all measurement and estimation summaries and align trials by
    (run, pipeline, sequential timestamp order).

    Parameters
    ----------
    version : str
        Experiment version (e.g. ``4.1``).
    machines: str
        A list with all machines that are to be included
    runs : list[str]
        Run subdirectory names (e.g. ``["standard", "parallel", "heavy"]``).
    exclude_pipelines : list[str] | None
        Pipeline names to exclude (default ``["demo"]``).

    Returns a wide DataFrame with one row per trial and columns::

        run, pipeline, trial_index
        Wattmeter[Wh], RAPL[Wh], Plugin[Wh], Plugin_CPU[Wh], Plugin_Memory[Wh], Ichnos[Wh]

    """
    if exclude_pipelines is None:
        exclude_pipelines = ["demo"]

    frames: dict[str, pd.DataFrame] = {}
    for method in methods:
        tool, suffix = _split_first_underscore(method)
        if tool in frames:
            continue
        trials = []
        for machine in machines:
            for run in runs:
                trial = _load_method(version, machine, run, tool, exclude_pipelines)
                trials.append(trial)
        trials = [t for t in trials if not t.empty]
        if not trials:
            continue
        frames[tool] = pd.concat(trials, ignore_index=True)

    first_method = methods[0]
    tool, suffix = _split_first_underscore(first_method)
    merged = frames[tool][["run", "machine", "pipeline", "trial_index", "num_parallel"]].copy()
    energy = _get_energy_str(suffix)
    merged[f"{first_method}[Wh]"] = frames[first_method][energy].values

    for method in methods[1:]:
        tool, suffix = _split_first_underscore(method)
        energy = _get_energy_str(suffix)
        merged = pd.merge(
            merged,
            frames[tool][["run", "machine", "pipeline", "trial_index", "num_parallel", energy]],
            on=["run", "machine", "pipeline", "trial_index", "num_parallel"],
            how="outer",
            suffixes=("", f"_{method}"),
        )
        merged = merged.rename(columns={energy: f"{method}[Wh]"})
        drop = [c for c in merged.columns if c.endswith(f"_{method}") and c != f"{method}[Wh]"]
        merged = merged.drop(columns=drop)

    return merged


def trial_level_errors(merged: pd.DataFrame) -> pd.DataFrame:
    """
    Compute per-trial percentage errors for each estimation method
    against both reference bounds (RAPL as lower, Wattmeter as upper).

    Returns a long-format DataFrame with columns::

        run, pipeline, trial_index, method, reference, pe, ape, within_band

    *pe*  = (estimate - reference) / reference
    *ape* = |pe|
    *within_band* = 1 if RAPL ≤ estimate ≤ Wattmeter, else 0
    """
    rows = []
    estimate_methods = ["Plugin", "Plugin_CPU", "Ichnos"]
    lower = "RAPL"
    upper = "Wattmeter"

    for _, trial in merged.iterrows():
        rapl = trial[f"{lower}[Wh]"]
        wm = trial[f"{upper}[Wh]"]
        if pd.isna(rapl) or pd.isna(wm) or rapl <= 0:
            continue

        for method in estimate_methods:
            est = trial[f"{method}[Wh]"]
            if pd.isna(est) or est <= 0:
                continue

            for ref_name, ref_val in [("RAPL", rapl), ("Wattmeter", wm)]:
                pe = (est - ref_val) / ref_val
                rows.append({
                    "run": trial["run"],
                    "pipeline": trial["pipeline"],
                    "trial_index": trial["trial_index"],
                    "num_parallel": trial["num_parallel"],
                    "machine": trial["machine"],
                    "method": method,
                    "reference": ref_name,
                    "pe": pe,
                    "ape": abs(pe),
                })

            within = int(rapl <= est <= wm)
            rows.append({
                "run": trial["run"],
                "pipeline": trial["pipeline"],
                "trial_index": trial["trial_index"],
                "num_parallel": trial["num_parallel"],
                "machine": trial["machine"],
                "method": method,
                "reference": "within_band",
                "pe": within,
                "ape": within,
            })

    return pd.DataFrame(rows)


def compute_accuracy_metrics(error_df: pd.DataFrame) -> pd.DataFrame:
    """
    Aggregate trial-level errors into per (method, pipeline, run) metrics.

    Returns a DataFrame with columns::

        method, pipeline, run, n_trials,
        MPE_RAPL, MAPE_RAPL, std_PE_RAPL,
        MPE_WM,   MAPE_WM,   std_PE_WM,
        within_band_fraction
    """
    rows = []
    for (method, pipeline, run, num_parallel, machine), grp in error_df.groupby(["method", "pipeline", "run", "num_parallel", "machine"]):
        n = len(grp[grp["reference"] == "RAPL"]["pe"])
        if n == 0:
            continue

        def _stats(ref: str):
            sub = grp[grp["reference"] == ref]
            pes = sub["pe"].values
            return float(np.mean(pes)), float(np.mean(np.abs(pes))), float(np.std(pes, ddof=1))

        mpe_r, mape_r, std_r = _stats("RAPL")
        mpe_w, mape_w, std_w = _stats("Wattmeter")
        wb = grp[grp["reference"] == "within_band"]["pe"].values
        wb_frac = float(np.mean(wb)) if len(wb) > 0 else 0.0

        rows.append({
            "method": method,
            "pipeline": pipeline,
            "run": run,
            "num_parallel": num_parallel,
            "machine": machine,
            "n_trials": n,
            "MPE_RAPL[%]": mpe_r * 100,
            "MAPE_RAPL[%]": mape_r * 100,
            "std_PE_RAPL[%]": std_r * 100,
            "MPE_WM[%]": mpe_w * 100,
            "MAPE_WM[%]": mape_w * 100,
            "std_PE_WM[%]": std_w * 100,
            "within_band_fraction": wb_frac,
        })

    return pd.DataFrame(rows)
