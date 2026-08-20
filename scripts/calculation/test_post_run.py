"""
Automated tests for post_run.py

Run tests with:
    uv run python -m pytest scripts/calculation/test_post_run.py -q
"""

import pytest

from scripts.calculation.post_run import (
    find_files,
    format_scaled,
    passthrough_session_value,
    session_value,
)


@pytest.mark.parametrize(
    "value,unit,expected",
    [
        (500, "B", "500 B"),
        (1_500, "B", "2 KB"),
        (1_500_000, "B", "1.5 MB"),
        (1_500_000_000, "B", "1.5 GB"),
        (0.5, "Wh", "500.00 mWh"),
        (2.5, "Wh", "2.50 Wh"),
        (0.5, "g", "500.00 mg"),
        (2.5, "g", "2.50 g"),
        (4.0, "W", "4.00 W"),
        (300.0, "gCO₂e/kWh", "300.00 gCO₂e/kWh"),
    ],
)
def test_format_scaled(value, unit, expected):
    assert format_scaled(value, unit) == expected


def test_format_scaled_unknown_unit_falls_back_to_str():
    assert format_scaled(42, "unknown") == "42"


def test_session_value_builds_raw_readable_structure():
    entry = session_value(4.0, unit="W", value_type="Number")
    assert entry["raw"] == {"value": 4.0, "type": "Number", "unit": "W", "scale": ""}
    # readable is auto-formatted from the numeric value + unit when not given explicitly
    assert entry["readable"] == "4.00 W"


def test_session_value_uses_explicit_readable_when_given():
    entry = session_value("COMPLETED", readable="COMPLETED", value_type="str")
    assert entry["raw"]["value"] == "COMPLETED"
    assert entry["readable"] == "COMPLETED"


def test_passthrough_session_value_carries_original_fields():
    values = {
        "cpus": {
            "raw": {"value": 8, "type": "Number", "unit": "", "scale": ""},
            "readable": "8",
        }
    }
    entry = passthrough_session_value(
        values, "cpus", unit_default="", type_default="Number"
    )
    assert entry["raw"]["value"] == 8
    assert entry["readable"] == "8"


def test_passthrough_session_value_falls_back_to_defaults_when_missing():
    # No "unit"/"type" keys in the original raw entry -> use the given defaults,
    # matching the field_map defaults used throughout summarize_co2session.
    values = {"duration": {"raw": {"value": 5000}, "readable": "5s"}}
    entry = passthrough_session_value(
        values, "duration", unit_default="ms", type_default="Duration"
    )
    assert entry["raw"]["unit"] == "ms"
    assert entry["raw"]["type"] == "Duration"


def test_find_files_matches_recursively(tmp_path):
    (tmp_path / "execution_trace_2025-01-01_00-00-00.txt").write_text("")
    (tmp_path / "other_file.txt").write_text("")
    sub = tmp_path / "nested"
    sub.mkdir()
    (sub / "execution_trace_2025-01-02_00-00-00.txt").write_text("")

    found = find_files(str(tmp_path), r"execution_trace_.*")
    names = {p.split("/")[-1] for p in found}
    assert names == {
        "execution_trace_2025-01-01_00-00-00.txt",
        "execution_trace_2025-01-02_00-00-00.txt",
    }
