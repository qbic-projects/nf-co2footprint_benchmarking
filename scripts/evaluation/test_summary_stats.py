"""
Automated tests for summary_stats.py

Run tests with:
    uv run python -m pytest scripts/evaluation/test_summary_stats.py -q
"""

import numpy as np
import pandas as pd
import pytest

from scripts.evaluation.summary_stats import (
    build_summary_dataframe,
    compute_pairwise_relative_diffs,
)


def test_compute_pairwise_relative_diffs_basic():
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

    expected = np.array([-0.2, -0.1])
    assert np.allclose(diffs, expected, rtol=1e-6)

    empty = compute_pairwise_relative_diffs(
        df,
        pipeline="p1",
        comparison_method="B",
        reference_method="Watt-Meter",
    )
    assert empty.size == 0


def test_build_summary_dataframe(tmp_path):
    plugin = pd.DataFrame(
        [
            {
                "observation_method": "nf-co2footprint (linear TDP)",
                "machine": "m1",
                "pipeline": "p1",
                "timestamp": "2025-01-01",
                "energy_consumption[Wh]": 10,
            }
        ]
    )
    plugin_path = tmp_path / "plugin.tsv"
    plugin.to_csv(plugin_path, sep="\t", index=False)

    measurement = pd.DataFrame(
        [
            {
                "observation_method": "Watt-Meter",
                "machine": "m1",
                "pipeline": "p1",
                "timestamp": "2025-01-01",
                "energy_consumption[Wh]": 12,
            }
        ]
    )
    measurement_path = tmp_path / "measurement.tsv"
    measurement.to_csv(measurement_path, sep="\t", index=False)

    ichnos = pd.DataFrame(
        [
            {
                "observation_method": "Ichnos (linear fit)",
                "power_model": "linear",
                "machine": "m1",
                "pipeline": "p1",
                "timestamp": "2025-01-01",
                "energy_consumption[Wh]": 14,
            }
        ]
    )
    ichnos_path = tmp_path / "ichnos.tsv"
    ichnos.to_csv(ichnos_path, sep="\t", index=False)

    out = build_summary_dataframe(
        str(plugin_path), str(measurement_path), str(ichnos_path)
    )

    methods = set(out["Method"])
    assert methods == {
        "nf-co2footprint (linear TDP)",
        "Watt-Meter",
        "Ichnos (linear fit)",
    }
    assert set(out["Pipeline"]) == {"p1"}

    for _, row in out.iterrows():
        if row["Method"] == "nf-co2footprint (linear TDP)":
            assert pytest.approx(row["Mean [Wh]"], rel=1e-6) == 10
        elif row["Method"] == "Watt-Meter":
            assert pytest.approx(row["Mean [Wh]"], rel=1e-6) == 12
        elif row["Method"] == "Ichnos (linear fit)":
            assert pytest.approx(row["Mean [Wh]"], rel=1e-6) == 14

    wm_row = out[out["Method"] == "Watt-Meter"].iloc[0]
    assert wm_row["Mean pairwise relative difference [%]"] == 0

    nf_row = out[out["Method"] == "nf-co2footprint (linear TDP)"].iloc[0]
    assert (
        pytest.approx(nf_row["Mean pairwise relative difference [%]"], rel=1e-3)
        == -16.67
    )

    ich_row = out[out["Method"] == "Ichnos (linear fit)"].iloc[0]
    assert (
        pytest.approx(ich_row["Mean pairwise relative difference [%]"], rel=1e-3)
        == 16.67
    )
