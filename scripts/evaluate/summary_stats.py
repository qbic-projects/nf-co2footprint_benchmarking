import pandas as pd
import numpy as np


def compute_pairwise_relative_diffs(
    df: pd.DataFrame,
    pipeline: str,
    comparison_method: str,
    reference_method: str,
    value_col: str = "Energy consumption[Wh]",
    time_col: str = "timestamp",
) -> np.ndarray:
    """
    Compute pairwise relative differences between a comparison method and a reference
    for a given pipeline. The formula is (reference - comparison) / reference.

    Returns
    -------
    np.ndarray of dimensionless ratios (e.g. 0.12 = 12 % lower than reference).
    """

    def get_sorted_values(method: str) -> np.ndarray:
        """Return sorted energy values for a single method in this pipeline."""
        return (
            df[(df["Pipeline"] == pipeline) & (df["Method"] == method)]
            .sort_values(time_col)[value_col]
            .values
        )

    comp_vals = get_sorted_values(comparison_method)
    ref_vals = get_sorted_values(reference_method)

    n = min(len(comp_vals), len(ref_vals))
    if n == 0:
        return np.array([])

    return np.array([(y - x) / x for x, y in zip(ref_vals[:n], comp_vals[:n])])


def build_summary_dataframe(
    plugin_summary: str, measurement_summary: str, ichnos_summary: str
) -> pd.DataFrame:
    """
    Read nf-co2footprint, Watt-Meter and Ichnos summaries, merge them,
    and compute a method-wise summary table with descriptive stats
    and pairwise relative difference to Watt-Meter.

    Returns
    -------
    pd.DataFrame with columns:
        Pipeline
        Method
        Mean [Wh]
        Std [Wh]
        #Trials
        Mean pairwise relative difference to Watt-Meter [%]
    """
    # --- Read and merge raw data
    plugin_df = pd.read_csv(plugin_summary, sep="\t", index_col=0)
    measurement_df = pd.read_csv(measurement_summary, sep="\t", index_col=0)
    ichnos_df = pd.read_csv(ichnos_summary, sep="\t", index_col=0).copy()
    ichnos_df["type"] = "ichnos-" + ichnos_df["power_model"]

    df = pd.concat([plugin_df, measurement_df, ichnos_df])

    df["type"] = df["type"].map(
        {
            "plugin": "nf-co2footprint (linear TDP)",
            "measurement": "Watt-Meter",
            "ichnos-linear": "Ichnos (linear fit)",
            "ichnos-baseline": "Ichnos (baseline fit)",
            "ichnos-minmax": "Ichnos (min–max fit)",
        }
    )

    df = df.rename(
        columns={
            "energy_consumption[Wh]": "Energy consumption[Wh]",
            "pipeline": "Pipeline",
            "type": "Method",
        }
    )

    # --- Compute per-pipeline, per-method statistics
    rows = []
    pipelines = df["Pipeline"].unique()
    methods = df["Method"].unique()

    for p in pipelines:
        p_data = df[df["Pipeline"] == p]

        for m in methods:
            m_data = p_data[p_data["Method"] == m].sort_values("timestamp")
            m_vals = m_data["Energy consumption[Wh]"].values
            if len(m_vals) == 0:
                continue

            mean_val = m_vals.mean()
            std_val = m_vals.std(ddof=1) if len(m_vals) > 1 else 0.0
            n_trials = len(m_vals)

            # --- pairwise relative differences vs Watt-Meter (reuse helper)
            if m == "Watt-Meter":
                pairwise_diffs = np.zeros(0)  # will yield mean=0, std=0
            else:
                pairwise_diffs = compute_pairwise_relative_diffs(
                    df,
                    pipeline=p,
                    comparison_method=m,
                    reference_method="Watt-Meter",
                    value_col="Energy consumption[Wh]",
                    time_col="timestamp",
                )

            pairwise_mean = pairwise_diffs.mean() * 100 if len(pairwise_diffs) else 0.0
            pairwise_std = (
                pairwise_diffs.std(ddof=1) * 100 if len(pairwise_diffs) > 1 else 0.0
            )

            rows.append(
                {
                    "Pipeline": p,
                    "Method": m,
                    "Mean [Wh]": mean_val,
                    "Std [Wh]": std_val,
                    "#Trials": n_trials,
                    "Mean pairwise relative difference [%]": pairwise_mean,
                    "Std pairwise relative difference [%]": pairwise_std,
                }
            )

    return pd.DataFrame(rows)
