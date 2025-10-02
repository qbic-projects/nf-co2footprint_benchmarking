import numpy as np
import pandas as pd
import pytest

from summary_stats import compute_pairwise_relative_diffs, build_summary_dataframe

"""
Automated tests for summary_stats.py

Run tests with:
    uv run pytest -q
"""


def test_compute_pairwise_relative_diffs_basic():
    # Construct a simple DataFrame with two methods and two pipelines
    df = pd.DataFrame(
        {
            "Pipeline": ["p1", "p1", "p1", "p1"],
            "Method": ["Watt-Meter", "Watt-Meter", "A", "A"],
            "Energy consumption[Wh]": [10, 20, 8, 18],
            "timestamp": pd.to_datetime(
                ["2025-01-01", "2025-01-02", "2025-01-01", "2025-01-02"]
            ),
        }
    )

    diffs = compute_pairwise_relative_diffs(
        df,
        pipeline="p1",
        comparison_method="A",
        reference_method="Watt-Meter",
        value_col="Energy consumption[Wh]",
        time_col="timestamp",
    )

    # For each pair (ref, comp): (comp - ref) / ref
    # day1: (8 - 10) / 10 = -0.2
    # day2: (18 - 20) / 20 = -0.1
    expected = np.array([-0.2, -0.1])
    assert np.allclose(diffs, expected, rtol=1e-6)

    # If one method is missing → empty array
    empty = compute_pairwise_relative_diffs(
        df,
        pipeline="p1",
        comparison_method="B",
        reference_method="Watt-Meter",
    )
    assert empty.size == 0


def test_build_summary_dataframe(tmp_path):
    """
    Create minimal plugin, measurement and ichnos TSVs and verify
    that build_summary_dataframe aggregates correctly.
    """
    # --- Prepare minimal plugin summary
    plugin = pd.DataFrame(
        [
            {
                "type": "plugin",
                "machine": "m1",
                "pipeline": "p1",
                "timestamp": "2025-01-01",
                "energy_consumption[Wh]": 10,
            }
        ]
    )
    plugin_path = tmp_path / "plugin.tsv"
    plugin.to_csv(plugin_path, sep="\t")

    # --- Prepare minimal measurement (Watt-Meter) summary
    measurement = pd.DataFrame(
        [
            {
                "type": "measurement",
                "machine": "m1",
                "pipeline": "p1",
                "timestamp": "2025-01-01",
                "energy_consumption[Wh]": 12,
            }
        ]
    )
    measurement_path = tmp_path / "measurement.tsv"
    measurement.to_csv(measurement_path, sep="\t")

    # --- Prepare minimal ichnos summary (linear model)
    ichnos = pd.DataFrame(
        [
            {
                "type": "ichnos",
                "power_model": "linear",
                "machine": "m1",
                "pipeline": "p1",
                "timestamp": "2025-01-01",
                "energy_consumption[Wh]": 14,
            }
        ]
    )
    ichnos_path = tmp_path / "ichnos.tsv"
    ichnos.to_csv(ichnos_path, sep="\t")

    # --- Run the function
    out = build_summary_dataframe(
        str(plugin_path), str(measurement_path), str(ichnos_path)
    )

    # It should contain one row per method (3 rows)
    methods = set(out["Method"])
    assert methods == {
        "nf-co2footprint (linear TDP)",
        "Watt-Meter",
        "Ichnos (linear fit)",
    }
    assert set(out["Pipeline"]) == {"p1"}

    # Check that the mean matches the input value for each method
    for _, row in out.iterrows():
        if row["Method"] == "nf-co2footprint (linear TDP)":
            assert pytest.approx(row["Mean [Wh]"], rel=1e-6) == 10
        elif row["Method"] == "Watt-Meter":
            assert pytest.approx(row["Mean [Wh]"], rel=1e-6) == 12
        elif row["Method"] == "Ichnos (linear fit)":
            assert pytest.approx(row["Mean [Wh]"], rel=1e-6) == 14

    # Watt-Meter is reference → pairwise difference should be 0
    wm_row = out[out["Method"] == "Watt-Meter"].iloc[0]
    assert wm_row["Mean pairwise relative difference [%]"] == 0

    # nf-co2footprint vs Watt-Meter: (10 - 12)/12 = -0.1666 = -16.66%
    nf_row = out[out["Method"] == "nf-co2footprint (linear TDP)"].iloc[0]
    assert (
        pytest.approx(nf_row["Mean pairwise relative difference [%]"], rel=1e-3)
        == -16.67
    )

    # Ichnos vs Watt-Meter: (14 - 12)/12 = 0.1666 = 16.66%
    ich_row = out[out["Method"] == "Ichnos (linear fit)"].iloc[0]
    assert (
        pytest.approx(ich_row["Mean pairwise relative difference [%]"], rel=1e-3)
        == 16.67
    )
