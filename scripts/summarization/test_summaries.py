"""
Automated tests for summarize.py

Run tests with:
    uv run python -m pytest scripts/summarization/test_summaries.py -q
"""

import os

import pandas as pd
import pytest
import yaml

from scripts.summarization.summarize import (
    _parse_iso8601_duration,
    determine_baseline,
    parse_rapl_timestamp,
    scale_time,
    scale_units,
    summarize_co2session,
    summarize_co2trace,
    summarize_ichnos,
    summarize_perf,
    summarize_rapl,
    summarize_turbostat,
    summarize_wattmeter,
)


def make_wattmeter_file(tmp_path):
    pipeline_dir = tmp_path / "pipelines" / "test_pipeline"
    pipeline_dir.mkdir(parents=True)
    path = pipeline_dir / "wattmeter_test_pipeline_2025-09-09_09-03-36.tsv"
    path.write_text(
        "timestamp\ton\tpower_mW\tvoltage_V\tcurrent_mA\tfrequency_Hz\tpowerFactor\ttotalEnergy_Wh\n"
        "2025-09-09T09:03:36.160933+00:00\tTrue\t113907\t233\t605\t49\t1\t0\n"
        "2025-09-09T09:03:37.160933+00:00\tTrue\t117965\t233\t616\t49\t1\t0\n"
    )
    return path



def test_summarize_wattmeter(tmp_path):
    path = make_wattmeter_file(tmp_path)
    df = summarize_wattmeter(str(path), run_name="run1", machine="m1", background_W=1.0, pipeline="test_pipeline")
    row = df.iloc[0]

    assert row["observation_method"] == "Watt-Meter"
    assert row["run"] == "run1"
    assert row["machine"] == "m1"
    assert row["pipeline"] == "test_pipeline"

    # time fields are converted from UTC to Europe/Berlin local time
    assert row["timestamp"] == pd.Timestamp("2025-09-09 11:03:36")
    assert row["start"] == pd.Timestamp("2025-09-09 11:03:36")
    assert row["end"] == pd.Timestamp("2025-09-09 11:03:37")
    assert pytest.approx(row["runtime[s]"], rel=1e-6) == 1.0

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


@pytest.mark.parametrize(
    "filename,expected",
    [
        ("rapl_energy_2025-09-29_12-00-00.txt", pd.Timestamp("2025-09-29 12:00:00")),
        ("rapl_2025-09-29_12-00-00.txt", pd.Timestamp("2025-09-29 12:00:00")),
    ],
)
def test_parse_rapl_timestamp(filename, expected):
    assert parse_rapl_timestamp(filename) == expected.to_pydatetime()


def test_summarize_co2trace(tmp_path):
    # Put the trace inside a pipeline directory so the pipeline name can be inferred from the parent folder
    pipeline_dir = tmp_path / "test_pipeline"
    pipeline_dir.mkdir()
    trace_path = pipeline_dir / "co2footprint_trace_2025-09-29_12-00-00.txt"

    df = pd.DataFrame(
        [
            {
                "powerdraw_cpu": "5 W",
                "energy_consumption": "1 mWh",
                "raw_energy_memory": "0.4 mWh",
                "raw_energy_processor": "0.6 mWh",
                "CO2e": "2 g",
                "realtime": "1s",
            },
            {
                "powerdraw_cpu": "5 W",
                "energy_consumption": "0.2 kWh",
                "raw_energy_memory": "0.1 kWh",
                "raw_energy_processor": "0.1 kWh",
                "CO2e": "0.3 kg",
                "realtime": "1h 20min",
            },
        ]
    )
    trace_path.write_text(df.to_csv(sep="\t", index=False))

    out = summarize_co2trace(str(trace_path), run_name="run1", machine="m1")
    assert out.shape[0] == 1

    row = out.iloc[0]
    assert row["observation_method"] == "nf-co2footprint (linear TDP)"
    assert row["run"] == "run1"
    assert row["machine"] == "m1"
    assert row["pipeline"] == "test_pipeline"
    assert pytest.approx(row["energy_consumption[Wh]"], rel=1e-6) == 200.001
    assert pytest.approx(row["total_energy_consumption[Wh]"], rel=1e-6) == 200.001
    assert pytest.approx(row["energy_consumption CPU[Wh]"], rel=1e-6) == 100.0006
    assert pytest.approx(row["energy_consumption memory[Wh]"], rel=1e-6) == 100.0004
    assert pytest.approx(row["CO2e[g]"], rel=1e-6) == 302.0
    assert pytest.approx(row["runtime[s]"], rel=1e-6) == 4801.0
    assert pytest.approx(row["powerdraw_cpu[W]"], rel=1e-6) == 5.0


def test_summarize_co2trace_empty_realtime(tmp_path):
    # The plugin leaves realtime empty for tasks that took 0 ms.
    trace_path = tmp_path / "co2footprint_trace_2025-09-29_12-00-00.txt"
    df = pd.DataFrame(
        [
            {
                "powerdraw_cpu": "5 W",
                "energy_consumption": "1 mWh",
                "raw_energy_memory": "0.4 mWh",
                "raw_energy_processor": "0.6 mWh",
                "CO2e": "2 g",
                "realtime": "1s",
            },
            {
                "powerdraw_cpu": "5 W",
                "energy_consumption": "0 Wh",
                "raw_energy_memory": "0 Wh",
                "raw_energy_processor": "0 Wh",
                "CO2e": "0 g",
                "realtime": "",
            },
        ]
    )
    trace_path.write_text(df.to_csv(sep="\t", index=False))

    out = summarize_co2trace(str(trace_path), run_name="run1", machine="m1")
    assert pytest.approx(out.iloc[0]["runtime[s]"], rel=1e-6) == 1.0


def test_summarize_co2session(tmp_path):
    pipeline_dir = tmp_path / "test_pipeline"
    pipeline_dir.mkdir()
    session_path = pipeline_dir / "co2footprint_data_2025-09-29_12-00-00.yaml"

    session = {
        "name": "test_session",
        "metaData": {"level": "session"},
        "values": {
            "status": {"raw": {"value": "COMPLETED", "type": "String"}},
            "duration": {
                "raw": {"value": 5000, "type": "Number", "unit": "ms", "scale": ""}
            },
            "realtime": {
                "raw": {"value": 6000, "type": "Number", "unit": "ms", "scale": ""}
            },
            "energy": {
                "raw": {"value": 10.0, "type": "Number", "unit": "Wh", "scale": ""}
            },
            "co2e": {"raw": {"value": 2.5, "type": "Number", "unit": "g", "scale": ""}},
            "ci": {"raw": {"value": 300.0, "type": "Number"}},
            "powerdrawCPU": {"raw": {"value": 4.0, "type": "Number"}},
            "cpuUsage": {"raw": {"value": 150.0, "type": "Number"}},
            "cpus": {"raw": {"value": 8, "type": "Number"}},
            "memory": {
                "raw": {"value": 8 * 10**9, "type": "Number", "unit": "B", "scale": ""}
            },
            "peak_rss": {
                "raw": {"value": 2 * 10**9, "type": "Number", "unit": "B", "scale": ""}
            },
            "peak_vmem": {
                "raw": {"value": 10 * 10**9, "type": "Number", "unit": "B", "scale": ""}
            },
            "read_bytes": {
                "raw": {"value": 3 * 10**9, "type": "Number", "unit": "B", "scale": ""}
            },
            "write_bytes": {
                "raw": {"value": 4 * 10**9, "type": "Number", "unit": "B", "scale": ""}
            },
            "rawEnergyProcessor": {
                "raw": {"value": 6.0, "type": "Number", "unit": "Wh", "scale": ""}
            },
            "rawEnergyMemory": {
                "raw": {"value": 4.0, "type": "Number", "unit": "Wh", "scale": ""}
            },
        },
        "children": [],
    }
    session_path.write_text(yaml.safe_dump(session))

    out = summarize_co2session(str(session_path), run_name="run1", machine="m1")
    row = out.iloc[0]

    assert row["observation_method"] == "nf-co2footprint (session)"
    assert row["run"] == "run1"
    assert row["machine"] == "m1"
    assert row["pipeline"] == "test_pipeline"
    assert row["status"] == "COMPLETED"
    assert pytest.approx(row["runtime[s]"], rel=1e-6) == 6.0
    assert pytest.approx(row["duration[s]"], rel=1e-6) == 5.0
    assert pytest.approx(row["energy_consumption[Wh]"], rel=1e-6) == 10.0
    assert pytest.approx(row["energy_consumption CPU[Wh]"], rel=1e-6) == 6.0
    assert pytest.approx(row["energy_consumption memory[Wh]"], rel=1e-6) == 4.0
    assert pytest.approx(row["CO2e[g]"], rel=1e-6) == 2.5
    assert pytest.approx(row["carbon_intensity[gCO2e/kWh]"], rel=1e-6) == 300.0
    assert pytest.approx(row["powerdraw_cpu[W]"], rel=1e-6) == 4.0
    assert pytest.approx(row["cpus"], rel=1e-6) == 8.0
    assert pytest.approx(row["cpu_usage[%]"], rel=1e-6) == 150.0
    assert pytest.approx(row["memory[GB]"], rel=1e-6) == 8.0
    assert pytest.approx(row["peak_rss[GB]"], rel=1e-6) == 2.0
    assert pytest.approx(row["peak_vmem[GB]"], rel=1e-6) == 10.0
    assert pytest.approx(row["read[GB]"], rel=1e-6) == 3.0
    assert pytest.approx(row["write[GB]"], rel=1e-6) == 4.0
    assert set(out.columns) == {
        "observation_method",
        "run",
        "machine",
        "pipeline",
        "timestamp",
        "status",
        "runtime[s]",
        "duration[s]",
        "energy_consumption CPU[Wh]",
        "energy_consumption memory[Wh]",
        "energy_consumption[Wh]",
        "CO2e[g]",
        "carbon_intensity[gCO2e/kWh]",
        "powerdraw_cpu[W]",
        "cpus",
        "cpu_usage[%]",
        "memory[GB]",
        "peak_rss[GB]",
        "peak_vmem[GB]",
        "read[GB]",
        "write[GB]",
    }


def test_summarize_ichnos(tmp_path):
    ichnos = {
        "Energy": [
            {
                "Energy Consumption (inc. PUE)": "1 kWh",
                "Task Memory Energy Consumption (inc. PUE)": "0.5 kWh",
                "Operational Carbon Emissions": "2 g",
                "Embodied Carbon Emissions": "3 g",
                "power model selected": "ichnos_linear",
            }
        ]
    }
    path = tmp_path / "ichnos_2025-09-29_12-00-00-summary.txt"
    path.write_text(yaml.safe_dump(ichnos))

    out = summarize_ichnos(
        str(path),
        run_name="run1",
        machine="test_machine",
        pipeline="test_pipeline",
    )
    assert out.shape[0] == 1

    row = out.iloc[0]
    assert row["observation_method"] == "Ichnos (linear fit)"
    assert row["run"] == "run1"
    assert row["machine"] == "test_machine"
    assert row["pipeline"] == "test_pipeline"
    assert pytest.approx(row["energy_consumption CPU[Wh]"], rel=1e-6) == 1000.0
    assert pytest.approx(row["energy_consumption memory[Wh]"], rel=1e-6) == 500.0
    assert pytest.approx(row["total_energy_consumption[Wh]"], rel=1e-6) == 1500.0
    assert pytest.approx(row["energy_consumption[Wh]"], rel=1e-6) == 1500.0
    assert pytest.approx(row["CO2e[g]"], rel=1e-6) == 2.0
    assert pytest.approx(row["embodied_CO2e[g]"], rel=1e-6) == 3.0
    assert row["power_model"] == "linear"


def make_perf_file(tmp_path, name, pkg_j, cores_j=None, ram_j=None, runtime_s=100.0):
    lines = [
        "# started on Wed Jun  3 03:21:17 2026",
        "",
        "",
        " Performance counter stats for 'system wide':",
        "",
        f"      {pkg_j:,.2f} Joules power/energy-pkg/",
    ]
    if cores_j is not None:
        lines.append(f"      {cores_j:,.2f} Joules power/energy-cores/")
    if ram_j is not None:
        lines.append(f"       {ram_j:,.2f} Joules power/energy-ram/")
    lines += ["", f"   {runtime_s:.9f} seconds time elapsed"]

    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n")
    return path


def test_summarize_perf_with_cores_and_ram(tmp_path):
    # Round numbers chosen for exact arithmetic: runtime=100s, pkg=200000J -> 2000W raw.
    path = make_perf_file(
        tmp_path,
        "rapl_energy_2025-09-29_12-00-00.txt",
        pkg_j=200_000.0,
        cores_j=150_000.0,
        ram_j=30_000.0,
        runtime_s=100.0,
    )

    row = summarize_perf(
        str(path),
        run_name="run1",
        machine="firefly",
        pipeline="taxprofiler",
        background_W=50.0,
        background_cores_W=25.0,
        background_ram_W=5.0,
    ).iloc[0]

    assert row["observation_method"] == "RAPL (perf stats)"
    assert pytest.approx(row["runtime[s]"], rel=1e-9) == 100.0

    # avg_power[W] must be background-subtracted; avg_total_power[W] raw.
    # (Regression check for a bug where avg_power[W] was silently the raw value.)
    assert pytest.approx(row["avg_total_power[W]"], rel=1e-9) == 2000.0
    assert pytest.approx(row["avg_power[W]"], rel=1e-9) == 1950.0
    assert (
        pytest.approx(row["total_energy_consumption[Wh]"], rel=1e-9) == 200_000 / 3600
    )
    assert (
        pytest.approx(row["energy_consumption[Wh]"], rel=1e-9)
        == (200_000 - 50 * 100) / 3600
    )

    assert pytest.approx(row["avg_total_power_cores[W]"], rel=1e-9) == 1500.0
    assert pytest.approx(row["avg_power_cores[W]"], rel=1e-9) == 1475.0
    assert (
        pytest.approx(row["total_energy_consumption cores[Wh]"], rel=1e-9)
        == 150_000 / 3600
    )
    assert (
        pytest.approx(row["energy_consumption cores[Wh]"], rel=1e-9)
        == (150_000 - 25 * 100) / 3600
    )

    assert pytest.approx(row["avg_total_power_memory[W]"], rel=1e-9) == 300.0
    assert pytest.approx(row["avg_power_memory[W]"], rel=1e-9) == 295.0
    assert (
        pytest.approx(row["total_energy_consumption memory[Wh]"], rel=1e-9)
        == 30_000 / 3600
    )
    assert (
        pytest.approx(row["energy_consumption memory[Wh]"], rel=1e-9)
        == (30_000 - 5 * 100) / 3600
    )


def test_summarize_perf_pkg_only(tmp_path):
    # Ramses-style RAPL output: only energy-pkg is exposed, no cores/ram breakdown.
    path = make_perf_file(
        tmp_path,
        "rapl_energy_2025-09-29_12-00-00.txt",
        pkg_j=200_000.0,
        runtime_s=100.0,
    )

    row = summarize_perf(
        str(path),
        run_name="run1",
        machine="ramses",
        pipeline="taxprofiler",
        background_W=50.0,
    ).iloc[0]

    assert pytest.approx(row["avg_total_power[W]"], rel=1e-9) == 2000.0
    assert pytest.approx(row["avg_power[W]"], rel=1e-9) == 1950.0

    # Cores/memory columns must be NaN (not 0 or missing) when not exposed by hardware,
    # and the raw/subtracted pair must be NaN together.
    assert pd.isna(row["avg_power_cores[W]"])
    assert pd.isna(row["avg_total_power_cores[W]"])
    assert pd.isna(row["avg_power_memory[W]"])
    assert pd.isna(row["avg_total_power_memory[W]"])


def test_summarize_turbostat(tmp_path):
    path = tmp_path / "rapl_2025-09-29_12-00-00.txt"
    # readlines()[1::2] picks lines at index 1, 3, ... -> power samples 50.0, 60.0
    path.write_text("PkgWatt\n50.0\n0.0\n60.0\n0.0\n")

    row = summarize_turbostat(
        str(path),
        run_name="run1",
        machine="firefly",
        pipeline="taxprofiler",
        background_W=5.0,
    ).iloc[0]

    assert row["observation_method"] == "RAPL (turbostat)"
    assert pytest.approx(row["avg_total_power[W]"], rel=1e-9) == 55.0
    assert pytest.approx(row["avg_power[W]"], rel=1e-9) == 50.0
    assert pytest.approx(row["runtime[s]"], rel=1e-9) == 1.0
    # sum of 0.5s * (power - background_W) / 3600 for each sample
    expected_energy = (0.5 * (50 - 5) + 0.5 * (60 - 5)) / 3600
    assert pytest.approx(row["energy_consumption[Wh]"], rel=1e-9) == expected_energy


def test_summarize_rapl_dispatches_by_first_line(tmp_path):
    perf_path = make_perf_file(
        tmp_path, "rapl_energy_2025-09-29_12-00-00.txt", pkg_j=100.0, runtime_s=1.0
    )
    turbostat_path = tmp_path / "rapl_2025-09-29_12-00-00.txt"
    turbostat_path.write_text("PkgWatt\n10.0\n0.0\n")

    perf_row = summarize_rapl(str(perf_path)).iloc[0]
    turbostat_row = summarize_rapl(str(turbostat_path)).iloc[0]

    assert perf_row["observation_method"] == "RAPL (perf stats)"
    assert turbostat_row["observation_method"] == "RAPL (turbostat)"


@pytest.mark.parametrize(
    "value,expected",
    [
        ("PT99H", pd.Timedelta(hours=99)),
        (
            "PT796H",
            pd.Timedelta(hours=796),
        ),  # pd.Timedelta's own ISO parser rejects this
        ("PT0S", pd.Timedelta(0)),
        ("PT0.036S", pd.Timedelta(seconds=0.036)),
        ("PT10M10.242S", pd.Timedelta(minutes=10, seconds=10.242)),
        ("PT1H", pd.Timedelta(hours=1)),
    ],
)
def test_parse_iso8601_duration(value, expected):
    assert _parse_iso8601_duration(value) == expected


def test_parse_iso8601_duration_rejects_malformed_input():
    with pytest.raises(AssertionError):
        _parse_iso8601_duration("not a duration")


def test_determine_baseline_treats_nan_as_zero(tmp_path):
    # Regression test: determine_baseline used to discard np.nan_to_num's return
    # value, so a NaN reading silently poisoned the whole mean (NaN in, NaN out)
    # instead of being treated as zero like the rest of the codebase expects.
    (tmp_path / "a.txt").write_text("")
    (tmp_path / "b.txt").write_text("")

    readings = {"a.txt": float("nan"), "b.txt": 10.0}

    def stub_summary_method(path):
        return {"avg_power[W]": readings[os.path.basename(path)]}

    baseline = determine_baseline(
        str(tmp_path), stub_summary_method, selection_method=lambda f: True
    )
    assert pytest.approx(baseline, rel=1e-9) == 5.0  # mean(0.0, 10.0), not NaN
