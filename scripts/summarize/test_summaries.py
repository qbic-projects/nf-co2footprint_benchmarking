"""
Automated tests for summaries.py

Run tests with:
    uv run pytest -q
"""

import os
import yaml
import pandas as pd
import pytest
from dateutil import parser

# Import the functions to test
from summaries import (
    summarize_energy_measurement_table,
    scale_units,
    scale_time,
    summarize_co2trace,
    summarize_ichnos,
)


def make_measurement_file(tmp_path):
    path = tmp_path / "measurement.tsv"
    path.write_text(
        "timestamp\ton\tpower_mW\tvoltage_V\tcurrent_mA\tfrequency_Hz\tpowerFactor\ttotalEnergy_Wh\n"
        "2025-09-09T09:03:36.160933+00:00\tTrue\t113907\t233\t605\t49\t1\t0\n"
        "2025-09-09T09:03:37.160933+00:00\tTrue\t117965\t233\t616\t49\t1\t0\n"
    )
    return path


def test_summarize_energy_measurement_table(tmp_path):
    path = make_measurement_file(tmp_path)
    df = summarize_energy_measurement_table(str(path), baseline_W=1.0)
    row = df.iloc[0]

    assert row["type"] == "measurement"

    # time fields
    assert row["start"] == parser.parse("2025-09-09T09:03:36.160933+00:00")
    assert row["end"] == parser.parse("2025-09-09T09:03:37.160933+00:00")
    assert pytest.approx(row["runtime[s]"], rel=1e-6) == 1.0

    # rounded first timestamp + 2 hours
    assert row["timestamp"] == pd.Timestamp("2025-09-09 11:04:00")

    # numeric checks
    assert pytest.approx(row["avg_total_power[W]"], rel=1e-4) == 115.936
    assert pytest.approx(row["avg_power[W]"], rel=1e-4) == 114.936
    assert pytest.approx(row["avg_current[A]"], rel=1e-4) == 0.6105
    assert pytest.approx(row["avg_voltage[V]"], rel=1e-4) == 233.0

    # energy calculations
    assert pytest.approx(row["energy_consumption[Wh]"], rel=1e-4) == 0.03192666
    assert pytest.approx(row["total_energy_consumption[Wh]"], rel=1e-4) == 0.03220444


@pytest.mark.parametrize(
    "value,scale,unit,target,expected",
    [
        ("1 kWh", None, "Wh", "", 1000.0),
        (1.0, "k", "Wh", "", 1000.0),
        (1000.0, "", "Wh", "k", 1.0),
    ],
)
def test_scale_units(value, scale, unit, target, expected):
    result = scale_units(value, scale, unit, target)
    assert pytest.approx(result, rel=1e-6) == expected


@pytest.mark.parametrize(
    "val,u,target,expected",
    [
        (60, "s", "min", 1.0),
        (1, "h", "s", 3600.0),
        (2, "min", "s", 120.0),
    ],
)
def test_scale_time(val, u, target, expected):
    result = scale_time(val, unit=u, targetUnit=target)
    assert pytest.approx(result, rel=1e-6) == expected


def test_summarize_co2trace(tmp_path):
    # Minimal nf-co2footprint trace
    trace_path = tmp_path / "co2footprint_trace_2025-09-29_12-00-00.txt"
    df = pd.DataFrame(
        [
            {
                "powerdraw_cpu": "5 W",
                "energy_consumption": "1 mWh",
                "CO2e": "2 g",
                "realtime": "1s",
            },
            {
                "powerdraw_cpu": "5 W",
                "energy_consumption": "0.2 kWh",
                "CO2e": "0.3 kg",
                "realtime": "1h 20min",
            },
        ]
    )
    trace_path.write_text(df.to_csv(sep="\t", index=False))
    out = summarize_co2trace(str(trace_path))
    assert out.shape[0] == 1
    assert pytest.approx(out["energy_consumption[Wh]"].iloc[0], rel=1e-6) == 200.001
    assert pytest.approx(out["CO2e[g]"].iloc[0], rel=1e-6) == 302.0
    assert pytest.approx(out["runtime[s]"].iloc[0], rel=1e-6) == 4801.0
    assert pytest.approx(out["powerdraw_cpu[W]"].iloc[0], rel=1e-6) == 5.0


def test_summarize_ichnos(tmp_path):
    # Minimal Ichnos summary YAML
    ichnos = {
        "Energy": [
            {
                "Energy Consumption (inc. PUE)": "1 kWh",
                "Memory Energy Consumption (inc. PUE)": "0.5 kWh",
                "Operational Carbon Emissions": "2 g",
                "Embodied Carbon Emissions": "3 g",
                "power model selected": "ichnos_linear",
            }
        ]
    }
    path = tmp_path / "ichnos_2025-09-29_12-00-00-summary.txt"
    path.write_text(yaml.safe_dump(ichnos))

    out = summarize_ichnos(str(path), machine="test_machine", pipeline="test_pipeline")
    assert out.shape[0] == 1
    # Check correct total energy (1 + 0.5 kWh = 1500 Wh)
    assert pytest.approx(out["energy_consumption[Wh]"].iloc[0], rel=1e-6) == 1500.0
    assert pytest.approx(out["CO2e[g]"].iloc[0], rel=1e-6) == 2.0
    assert pytest.approx(out["embodied_CO2e[g]"].iloc[0], rel=1e-6) == 3.0
    assert out["power_model"].iloc[0] == "linear"
