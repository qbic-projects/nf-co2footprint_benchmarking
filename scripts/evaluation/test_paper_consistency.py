"""
Consistency checks between the paper tables (scripts/evaluation/paper_tables.py,
notebooks/paper_tables.ipynb) and the paper figures
(scripts/visualization/paper_visualizations.py, notebooks/paper_visualizations.ipynb):
wherever a figure shows the same quantity as a table, both must agree, and
the saved outputs must be up to date.

Run from the repo root with:
    uv run python -m pytest scripts/evaluation/test_paper_consistency.py -q
"""

import ast
import io
import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd
import pytest

from scripts.evaluation import paper_tables as pt
from scripts.evaluation.accuracy_stats import (
    load_all_energy_data,
    load_execution_traces,
    load_model_comparison_data,
)
from scripts.visualization import paper_visualizations as pv

VIS_NOTEBOOK = Path("notebooks") / "paper_visualizations.ipynb"
TOL = 0.05  # percentage points / Wh; everything should match to rounding
PARALLEL_VERSION = dict(pt.PARALLEL_RUNS)


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


# ── Data, loaded once per test session ────────────────────────────────────────


@pytest.fixture(scope="session")
def tables():
    """Table-side per-replicate frames for the default runs."""
    return {
        "tdp": pt.add_machine_specific_memory(pt.load_default_runs(pt.TDP_FILE)),
        "linear": pt.load_default_runs(pt.LINEAR_FILE),
        "ichnos_linear": pt.load_default_runs(pt.ICHNOS_LINEAR_FILE),
        "ichnos_minmax": pt.load_default_runs(pt.ICHNOS_MINMAX_FILE),
    }


@pytest.fixture(scope="session")
def figure_data():
    """Figure-side inputs, loaded as in paper_visualizations.ipynb."""

    def _default(loader, **kwargs):
        return loader(
            version="4.9",
            machines=["firefly", "ramses"],
            runs=["standard"],
            **kwargs,
        )

    return {
        "energy": _default(load_all_energy_data, exclude_pipelines=["demo"]),
        "trace": _default(load_execution_traces),
        "model_acc": _default(
            load_model_comparison_data,
            exclude_pipelines=["demo"],
            pipeline_order=pv.PIPELINE_ORDER,
        ),
    }


def _mean(frame, col):
    return frame.groupby(["machine", "pipeline"])[col].mean()


def _vis_cell_containing(text):
    cells = json.loads(VIS_NOTEBOOK.read_text())["cells"]
    return next("".join(c["source"]) for c in cells if text in "".join(c["source"]))


# ── Hand-copied values in paper_visualizations.ipynb ──────────────────────────


def test_cpu_usage_vs_error_runs_match_all_runs_table():
    """The figure's run list (written out in the notebook) is the table's."""
    cell = _vis_cell_containing("load_cpu_usage_vs_error_data(")
    specs_src = re.search(r"specs=(\[.*?\n    \])", cell, re.DOTALL).group(1)
    figure_specs = {tuple(s) for s in ast.literal_eval(specs_src)}
    table_specs = {s[:4] for s in pt.ALL_RUNS_TDP_SPECS}
    assert figure_specs == table_specs


# ── Figures vs. tables ────────────────────────────────────────────────────────


def test_energy_components_match_tables(tables, figure_data):
    """energy_components / panel (a) of estimation_accuracy_overview."""
    scaled = pv._scale_energy_components_proportional(
        figure_data["energy"], figure_data["trace"]
    )
    scaled["pipeline"] = scaled["pipeline"].astype(str)
    bars = scaled.groupby(["machine", "pipeline"]).mean(numeric_only=True)
    tdp = tables["tdp"]
    expected = {
        "Plugin_CPU[Wh]": _mean(tdp, "energy_consumption CPU[Wh]"),
        "Plugin_memory[Wh]": _mean(tdp, "energy_consumption memory[Wh]"),
    }
    for key, row in bars.iterrows():
        for col, ref in expected.items():
            assert row[col] == pytest.approx(ref[key], abs=TOL), (key, col)
        rapl = row["RAPL_workflow[Wh]"] + row["RAPL_baseline[Wh]"]
        wm = row["Wattmeter_workflow[Wh]"] + row["Wattmeter_baseline[Wh]"]
        assert rapl == pytest.approx(_mean(tdp, "rapl_prop[Wh]")[key], abs=TOL), key
        assert wm == pytest.approx(_mean(tdp, "wm_prop[Wh]")[key], abs=TOL), key
        if pd.notna(row.get("RAPL_memory_workflow[Wh]")):
            ram = row["RAPL_memory_workflow[Wh]"] + row["RAPL_memory_baseline[Wh]"]
            assert ram == pytest.approx(
                _mean(tdp, "rapl_mem_prop[Wh]")[key], abs=TOL
            ), key


def test_cpu_usage_vs_error_matches_tables():
    """plot_cpu_usage_vs_error / panel (b) of estimation_accuracy_overview."""
    data = pv.load_cpu_usage_vs_error_data([s[:4] for s in pt.ALL_RUNS_TDP_SPECS])
    for machine, version, run, filename, _ in pt.ALL_RUNS_TDP_SPECS:
        for model, file in [("TDP", filename), ("Linear fit", pt.LINEAR_FILE)]:
            est = pt.load_estimates(machine, version, run, file)
            for pipeline, e in est.groupby("pipeline"):
                fig = data[
                    (data["machine"] == machine)
                    & (data["version"] == version)
                    & (data["run"] == run)
                    & (data["pipeline"] == pipeline)
                    & (data["model"] == model)
                ]
                where = (machine, version, run, pipeline, model)
                assert len(fig) == len(e), where
                assert fig["err_pct"].mean() == pytest.approx(
                    e["err_rapl_prop[%]"].mean(), abs=TOL
                ), where
                assert fig["cpu_utilization_pct"].mean() == pytest.approx(
                    100 * e["conc_cpu_usage"].iloc[0] / pt.MACHINE_CORES[machine],
                    abs=TOL,
                ), where


def test_scatter_legend_mape_matches_tables(tables):
    """plot_cpu_usage_vs_error's legend: MAPE per machine, as in the tables
    (mean |PE| per pipeline over its repeats, then over the machine's
    pipelines) -- here for the TDP model over the default (standard) runs."""
    specs = [s[:4] for s in pt.ALL_RUNS_TDP_SPECS if s[2] == "standard"]
    data = pv.load_cpu_usage_vs_error_data(specs)
    fig = pv.plot_cpu_usage_vs_error(data)
    text = " ".join(t.get_text() for t in fig.legends[0].get_texts())
    expected = pt.mape_by_machine(tables["tdp"], "err_rapl_prop[%]")
    for machine, value in expected.items():
        assert f"{machine.capitalize()} {value:.0f}%" in text, (machine, text)


@pytest.mark.parametrize("fit_method", ["linear", "minmax"])
def test_idle_attribution_explainer_matches_tables(tables, figure_data, fit_method):
    """Each dot vs. the table error with the same estimate and reference."""
    fig = pv.plot_idle_attribution_explainer(
        figure_data["model_acc"],
        runs={"firefly": ["standard"], "ramses": ["standard"]},
        version={"firefly": "4.9", "ramses": "4.9"},
        fit_method=fit_method,
    )
    ax = fig.axes[0]
    labels = [t.get_text() for t in ax.get_yticklabels()]
    ichnos = tables["ichnos_linear" if fit_method == "linear" else "ichnos_minmax"]
    # Dots are drawn per row in convention order: Ichnos+, allocated cores, TDP.
    expected = [
        _mean(ichnos, "err_rapl_total[%]"),
        _mean(tables["linear"], "err_rapl_prop[%]"),
        _mean(tables["tdp"], "err_rapl_prop[%]"),
    ]
    dots = [c.get_offsets()[0] for c in ax.collections]
    assert len(dots) == 3 * len(labels)
    for i, (x, y) in enumerate(dots):
        label = labels[round(y)]
        machine, pipeline = label.split(" / ")
        key = (machine.lower(), pipeline.removeprefix("nf-core/"))
        assert x == pytest.approx(expected[i % 3][key], abs=TOL), (label, i % 3)


def test_model_comparison_bars_match_tables(tables, figure_data):
    """plot_model_comparison_bars (Ramses rnaseq)."""
    row = pv._compute_single_run_model_data(
        "ramses",
        "rnaseq",
        figure_data["model_acc"],
        ["standard"],
        "4.9",
        pt.BASE,
        pt.TS_DIR,
        "linear",
    )
    key = ("ramses", "rnaseq")
    pairs = [
        (row["rapl_workflow"] + row["rapl_idle_alloc"], tables["tdp"], "rapl_prop[Wh]"),
        (row["rapl_workflow"] + row["rapl_idle_full"], tables["tdp"], "rapl_total[Wh]"),
        (row["tdp_total_Wh"], tables["tdp"], "energy_consumption CPU[Wh]"),
        (
            row["linear_dynamic_Wh"] + row["linear_idle_alloc_Wh"],
            tables["linear"],
            "energy_consumption CPU[Wh]",
        ),
        (
            row["linear_dynamic_Wh"] + row["linear_idle_full_Wh"],
            tables["ichnos_linear"],
            "energy_consumption CPU[Wh]",
        ),
    ]
    for value, frame, col in pairs:
        assert value == pytest.approx(_mean(frame, col)[key], abs=TOL), col


def test_parallel_scaling_figure_matches_tables():
    """plot_parallel_combined (TDP vs. RAPL-pkg-total and RAPL-pkg-prop)."""
    runs = list(PARALLEL_VERSION)
    energy = pd.concat(
        [
            load_all_energy_data(
                version=v, machines=["ramses"], runs=[r], exclude_pipelines=["demo"]
            )
            for r, v in PARALLEL_VERSION.items()
        ],
        ignore_index=True,
    )
    energy = energy[energy["pipeline"] == "taxprofiler"]
    fig = pv.plot_parallel_combined(
        energy_df=energy, runs=runs, version=PARALLEL_VERSION
    )
    columns = {
        "Plugin CPU vs. RAPL-pkg-total": "err_rapl_total[%]",
        "Plugin CPU vs. RAPL-pkg-prop": "err_rapl_prop[%]",
    }
    lines = [l for l in fig.axes[0].get_lines() if l.get_label() in columns]
    assert len(lines) == len(columns)
    for line in lines:
        for run, y in zip(runs, line.get_ydata()):
            est = pt.load_estimates("ramses", PARALLEL_VERSION[run], run, pt.TDP_FILE)
            est = est[est["pipeline"] == "taxprofiler"]
            assert y == pytest.approx(est[columns[line.get_label()]].mean(), abs=TOL), (
                line.get_label(),
                run,
            )


# ── Saved outputs are up to date ──────────────────────────────────────────────


def test_saved_table_csvs_are_up_to_date(tables):
    """out/tables/csv matches what paper_tables.ipynb would write now
    (including the calibration data read by plot_calibration_comparison)."""
    tdp, linear = tables["tdp"], tables["linear"]
    cpu, mem = pt.build_calibration_plot_data(tdp, linear)
    fresh = {
        "all_runs_tdp": pt.build_all_runs_tdp_table(),
        "calibration_ichnos": pt.build_calibration_ichnos_table(),
        "calibration_cpu": cpu,
        "calibration_mem": mem,
        "plugin_overhead": pt.build_plugin_overhead_table(),
        "plugin_coverage": pt.build_head_overhead_table(),
    }
    stale = [
        name
        for name, table in fresh.items()
        if not _csv_matches(pt.CSV_DIR / f"{name}.csv", table)
    ]
    assert not stale, f"re-run paper_tables.ipynb; stale CSVs: {stale}"


def _csv_matches(path, table):
    """Whether the saved CSV at path holds the same values as table. Numbers
    are compared with a tight relative tolerance, since numpy/pandas
    versions can differ in the last floating-point digit."""
    saved = pd.read_csv(path)
    fresh = pd.read_csv(io.StringIO(table.to_csv(index=False)))
    try:
        pd.testing.assert_frame_equal(saved, fresh, check_exact=False, rtol=1e-9)
    except AssertionError:
        return False
    return True


# ── Calibration figure ──────────────────────────────────────────


def test_memory_errors_match_tables(tables):
    """Panel (b) of plot_calibration_figure: same per-replicate memory errors
    as the calibration table for the default runs."""
    mem = pt.load_memory_error_data()
    default_runs = mem[mem["run"] == "standard"]
    tdp = tables["tdp"]
    for model, col in [
        ("Default constant", "err_rapl_mem_prop[%]"),
        ("Machine-specific constant", "err_mem_machine_const[%]"),
    ]:
        fig_side = (
            default_runs[default_runs["model"] == model]
            .groupby(["machine", "pipeline"])["err_pct"]
            .mean()
        )
        table_side = _mean(tdp.dropna(subset=[col]), col)
        pd.testing.assert_series_equal(
            fig_side, table_side, check_names=False, atol=TOL
        )


def test_parallel_breakdown_totals_match_tables():
    """plot_parallel_energy_breakdown: bar totals are the linear-fit plugin
    estimate and RAPL-pkg-prop, and the model-based dynamic/idle split
    reproduces the reported plugin energy to within 2%."""
    data = pt.load_linear_parallel_breakdown()
    _, intercept = pt.linear_cpu_model("ramses")
    for n, (run, version) in enumerate(pt.PARALLEL_RUNS.items(), start=1):
        d = data[data["instances"] == n]
        est = pt.load_estimates("ramses", version, run, pt.LINEAR_FILE)
        est = est[est["pipeline"] == "taxprofiler"]
        plugin = d["plugin_dynamic[Wh]"] + d["plugin_idle[Wh]"]
        rapl = d["rapl_workflow[Wh]"] + d["rapl_idle_prop[Wh]"]
        assert plugin.mean() == pytest.approx(
            est["energy_consumption CPU[Wh]"].mean(), abs=TOL
        ), run
        assert rapl.mean() == pytest.approx(est["rapl_prop[Wh]"].mean(), abs=TOL), run
        trace = pt.read_summary(
            "ramses", version, run, "summary_execution_trace_runs.tsv"
        )
        trace = trace[trace["pipeline"] == "taxprofiler"].set_index("replicate")
        model_idle = intercept * trace.loc[d["replicate"], "cpu_time[CPUh]"].to_numpy()
        model_total = d["plugin_dynamic[Wh]"].to_numpy() + model_idle
        assert model_total == pytest.approx(plugin.to_numpy(), rel=0.02), run


def test_parallel_errors_match_tables():
    """plot_idle_attribution_comparison (b): per-instance mean errors are the
    linear-fit and Ichnos+ errors of the parallel runs."""
    errors = pt.load_parallel_errors()
    for n, (run, version) in enumerate(pt.PARALLEL_RUNS.items(), start=1):
        for model, filename, col in [
            ("Linear fit", pt.LINEAR_FILE, "err_rapl_prop[%]"),
            ("Ichnos+", pt.ICHNOS_LINEAR_FILE, "err_rapl_total[%]"),
        ]:
            est = pt.load_estimates("ramses", version, run, filename)
            expected = est.loc[est["pipeline"] == "taxprofiler", col].mean()
            sub = errors[(errors["instances"] == n) & (errors["model"] == model)]
            assert sub["err_pct"].mean() == pytest.approx(expected, abs=TOL), (n, model)
