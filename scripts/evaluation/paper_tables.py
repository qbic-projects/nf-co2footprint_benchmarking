"""
Data loading and table builders for notebooks/paper_tables.ipynb.

Everything works on per-replicate frames: one row per (machine, run,
pipeline, replicate), with an energy estimate (plugin or Ichnos+), the
matching RAPL/Wattmeter references and the resulting percentage errors.
Replicates are matched across summary files by timestamp order within each
pipeline, and the `demo` pipeline is always excluded.

Proportional-idle references (the "-prop" columns) add the share of the
machine's idle energy that matches the workflow's mean allocated cores
(CPU: cpus_concurrent / logical cores) or mean requested memory (memory:
memory_concurrent / total memory) to the baseline-subtracted measurement.
"""

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


# ── Configuration ─────────────────────────────────────────────────────────────

BASE = Path("out") / "measurements"
TABLE_DIR = Path("out") / "tables"
CSV_DIR = TABLE_DIR / "csv"
TS_DIR = Path("dependencies") / "ichnos" / "data" / "ts"
ICHNOS_NODE_CONFIG = Path("assets") / "node_config_ichnos.json"

# Default run set used by every table except the all-runs table.
RUNS = {
    "ramses": ("4.9", ["standard"]),
    "firefly": ("4.9", ["standard"]),
}

PIPELINE_ORDER = ["demo", "detaxizer", "taxprofiler", "rnaseq"]
MACHINE_CORES = {"ramses": 64, "firefly": 12}
# Installed memory in decimal GB, the unit of memory_concurrent[GB]
# (bytes / 10^9). Firefly: 128 GiB (lsmem; sold as "128 GB"). Ramses: 130 GiB
# per the user, not verified; it has no RAPL memory domain, so its value does
# not enter any result.
MACHINE_MEMORY_GB = {"ramses": 130 * 2**30 / 10**9, "firefly": 128 * 2**30 / 10**9}

TDP_FILE = "summary_plugin_post_run_runs.tsv"
LINEAR_FILE = "summary_plugin_post_run_linear_fit_runs.tsv"
ICHNOS_LINEAR_FILE = "summary_ichnos_linear_runs.tsv"

# Plugin default memory power draw [W/GB] (post_run.py default).
DEFAULT_MEM_DRAW = 0.3725

# The plugin counts memory in decimal GB (bytes / 10^9); Ichnos's mem_draw
# (and the stress-ng calibration behind it) is per GiB (bytes / 2^30).
GB_PER_GIB = 2**30 / 10**9

# All runs shown in panel (b) of plot_estimation_accuracy_overview: (machine, version, run, TDP plugin
# summary file, reader-facing run label). All runs are version 4.9; "memory-
# optimized" runs request the HTML report's recommended memory per process.
ALL_RUNS_TDP_SPECS = [
    ("ramses", "4.9", "standard", TDP_FILE, "single"),
    ("ramses", "4.9", "taxprofiler-memory-optimized", TDP_FILE, "memory-optimized"),
    ("ramses", "4.9", "taxprofiler-memory-optimized-parallel-2", TDP_FILE, "2× parallel (memory-optimized)"),
    ("ramses", "4.9", "taxprofiler-memory-optimized-parallel-3", TDP_FILE, "3× parallel (memory-optimized)"),
    ("ramses", "4.9", "taxprofiler-memory-optimized-parallel-4", TDP_FILE, "4× parallel (memory-optimized)"),
    ("ramses", "4.9", "detaxizer-memory-optimized", TDP_FILE, "memory-optimized"),
    ("ramses", "4.9", "rnaseq-memory-optimized", TDP_FILE, "memory-optimized"),
    ("ramses", "4.9", "rnaseq-memory-optimized-parallel-2", TDP_FILE, "2× parallel (memory-optimized)"),
    ("firefly", "4.9", "standard", TDP_FILE, "single"),
]

# Ramses taxprofiler with 1-4 concurrent instances: (run -> version), all
# memory-optimized; the single instance is the 1x baseline.
PARALLEL_RUNS = {
    "taxprofiler-memory-optimized": "4.9",
    "taxprofiler-memory-optimized-parallel-2": "4.9",
    "taxprofiler-memory-optimized-parallel-3": "4.9",
    "taxprofiler-memory-optimized-parallel-4": "4.9",
}

_KEYS = ["machine", "run", "pipeline", "replicate"]


# ── Formatting and output ─────────────────────────────────────────────────────


def fmt_mean_sd(values, digits=1):
    """Format a Series as "mean ± sd" (sample SD); just the mean for a
    single value, "-" if there is nothing to average."""
    values = pd.Series(values).dropna()
    if values.empty:
        return "-"
    if len(values) == 1:
        return f"{values.mean():.{digits}f}"
    return f"{values.mean():.{digits}f} ± {values.std(ddof=1):.{digits}f}"


def with_nf_core_prefix(table):
    """Paper tables show pipelines as "nf-core/<name>" (as the figures do);
    applied as the last step of each table builder, after sorting."""
    out = table.copy()
    out["Pipeline"] = out["Pipeline"].map(
        lambda p: f"nf-core/{p}" if p in PIPELINE_ORDER else p
    )
    return out


def sort_pipelines(table):
    """Sort a table by (Machine,) Pipeline in PIPELINE_ORDER."""
    rank = {p: i for i, p in enumerate(PIPELINE_ORDER)}
    d = table.copy()
    d["_rank"] = d["Pipeline"].astype(str).map(rank).fillna(len(PIPELINE_ORDER))
    sort_cols = (["Machine"] if "Machine" in d.columns else []) + ["_rank"]
    return d.sort_values(sort_cols).drop(columns="_rank").reset_index(drop=True)


def save_table_as_figure(table, path, title=None, figsize=(14, 7)):
    fig, ax = plt.subplots(figsize=figsize)
    ax.axis("off")
    tbl = ax.table(
        cellText=table.values, colLabels=table.columns, loc="center", cellLoc="center"
    )
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(9)
    tbl.auto_set_column_width(col=list(range(len(table.columns))))
    tbl.scale(1.0, 1.45)
    for (row, _), cell in tbl.get_celld().items():
        if row == 0:
            cell.set_text_props(weight="bold")
            cell.set_facecolor("#EAECEF")
    if title:
        ax.set_title(title, pad=16)
    fig.tight_layout()
    fig.savefig(path, dpi=300, bbox_inches="tight")
    plt.show()


def save_table(table, csv_name, png_name=None, title=None, figsize=None):
    """Write `table` to CSV_DIR/<csv_name>.csv and, if `png_name` is given,
    render it to TABLE_DIR/<png_name>."""
    CSV_DIR.mkdir(parents=True, exist_ok=True)
    table.to_csv(CSV_DIR / f"{csv_name}.csv", index=False)
    if png_name is not None:
        save_table_as_figure(table, TABLE_DIR / png_name, title=title, figsize=figsize)


# ── Per-replicate data ────────────────────────────────────────────────────────


def _pct_err(estimate, reference):
    return 100 * (estimate - reference) / reference


def read_summary(machine, version, run, filename):
    """One run's summary TSV without `demo`, with a `replicate` number per
    pipeline (timestamp order). Empty frame if the file doesn't exist."""
    path = BASE / machine / version / run / "summaries" / filename
    if not path.exists():
        return pd.DataFrame()
    d = pd.read_csv(path, sep="\t")
    d = d[d["pipeline"] != "demo"].copy()
    d["timestamp"] = pd.to_datetime(d["timestamp"])
    d = d.sort_values(["pipeline", "timestamp"]).reset_index(drop=True)
    d["replicate"] = d.groupby("pipeline").cumcount() + 1
    d["machine"] = machine
    d["run"] = run
    return d


def load_references(machine, version, run):
    """Per-replicate RAPL/Wattmeter references for one run, plus the
    per-pipeline scaling factors behind the proportional-idle references."""
    rapl = read_summary(machine, version, run, "summary_rapl_runs.tsv")
    wm = read_summary(machine, version, run, "summary_wattmeter_runs.tsv")
    trace = read_summary(machine, version, run, "summary_execution_trace_runs.tsv")

    refs = rapl[_KEYS].copy()
    refs["runtime[s]"] = rapl["runtime[s]"]
    refs["rapl_workflow[Wh]"] = rapl["energy_consumption[Wh]"]
    refs["rapl_total[Wh]"] = rapl["total_energy_consumption[Wh]"]
    refs["rapl_mem_workflow[Wh]"] = rapl.get("energy_consumption memory[Wh]", np.nan)
    refs["rapl_mem_total[Wh]"] = rapl.get("total_energy_consumption memory[Wh]", np.nan)
    if not wm.empty:
        refs = refs.merge(
            wm[
                _KEYS + ["energy_consumption[Wh]", "total_energy_consumption[Wh]"]
            ].rename(
                columns={
                    "energy_consumption[Wh]": "wm_workflow[Wh]",
                    "total_energy_consumption[Wh]": "wm_total[Wh]",
                }
            ),
            on=_KEYS,
            how="left",
        )
    else:
        refs["wm_workflow[Wh]"] = refs["wm_total[Wh]"] = np.nan

    scales = (
        trace.groupby("pipeline")
        .agg(
            cpu_scale=("cpus_concurrent", "mean"),
            mem_scale=("memory_concurrent[GB]", "mean"),
            conc_cpu_usage=("cpu_usage_concurrent[CPUs]", "mean"),
        )
        .reset_index()
    )
    scales["cpu_scale"] /= MACHINE_CORES[machine]
    scales["mem_scale"] /= MACHINE_MEMORY_GB[machine]
    refs = refs.merge(scales, on="pipeline", how="left")

    def _prop(workflow, total, scale):
        return refs[workflow] + (refs[total] - refs[workflow]) * refs[scale]

    refs["rapl_prop[Wh]"] = _prop("rapl_workflow[Wh]", "rapl_total[Wh]", "cpu_scale")
    refs["wm_prop[Wh]"] = _prop("wm_workflow[Wh]", "wm_total[Wh]", "cpu_scale")
    refs["rapl_mem_prop[Wh]"] = _prop(
        "rapl_mem_workflow[Wh]", "rapl_mem_total[Wh]", "mem_scale"
    )
    return refs


def load_estimates(machine, version, run, filename):
    """Per-replicate energy estimates from one summary file (plugin or
    Ichnos+), joined with that run's references and errors against them:
    CPU vs. RAPL-cpu-prop and RAPL-cpu-total, total vs. WM-prop, memory vs.
    RAPL-mem-prop."""
    est = read_summary(machine, version, run, filename)
    if est.empty:
        return pd.DataFrame()
    cols = ["energy_consumption[Wh]", "energy_consumption CPU[Wh]"]
    if "energy_consumption memory[Wh]" in est.columns:
        cols.append("energy_consumption memory[Wh]")
    d = est[_KEYS + cols].merge(
        load_references(machine, version, run), on=_KEYS, how="left"
    )
    cpu = d["energy_consumption CPU[Wh]"]
    d["err_rapl_prop[%]"] = _pct_err(cpu, d["rapl_prop[Wh]"])
    d["err_rapl_total[%]"] = _pct_err(cpu, d["rapl_total[Wh]"])
    d["err_wm_prop[%]"] = _pct_err(d["energy_consumption[Wh]"], d["wm_prop[Wh]"])
    if "energy_consumption memory[Wh]" in d.columns:
        d["err_rapl_mem_prop[%]"] = _pct_err(
            d["energy_consumption memory[Wh]"], d["rapl_mem_prop[Wh]"]
        )
    return d


def load_default_runs(filename):
    """load_estimates for every run in RUNS, concatenated."""
    frames = [
        load_estimates(machine, version, run, filename)
        for machine, (version, runs) in RUNS.items()
        for run in runs
    ]
    return pd.concat([f for f in frames if not f.empty], ignore_index=True)


def add_machine_specific_memory(estimates):
    """Add the memory estimate with a machine-specific constant (Ichnos's
    per-machine calibration, assets/node_config_ichnos.json) instead of the
    plugin default, and its error vs. RAPL-mem-prop. Both models scale
    linearly with memory x runtime, so this is the default estimate rescaled
    by the ratio of constants. mem_draw is W/GiB and the plugin estimate uses
    decimal GB, so mem_draw is first converted to W/GB."""
    node_cfg = json.loads(ICHNOS_NODE_CONFIG.read_text())
    mem_draw = {
        m: cfg["default"]["mem_draw"] / GB_PER_GIB for m, cfg in node_cfg.items()
    }
    d = estimates.copy()
    d["memory_machine_const[Wh]"] = (
        d["energy_consumption memory[Wh]"]
        * d["machine"].map(mem_draw)
        / DEFAULT_MEM_DRAW
    )
    d["err_mem_machine_const[%]"] = _pct_err(
        d["memory_machine_const[Wh]"], d["rapl_mem_prop[Wh]"]
    )
    return d


# ── 1.1 Accuracy under default configuration ─────────────────────────────────


def build_all_runs_tdp_table(specs=ALL_RUNS_TDP_SPECS):
    """Plugin accuracy (TDP model), one row per (run, pipeline) in `specs`:
    CPU utilization and reserved cores (mean concurrent used / allocated
    cores as % of the machine's logical cores), plugin estimates, the
    proportional-idle references and the errors against them. Runtime is
    the RAPL measurement window. For parallel-N runs all energies
    and the runtime refer to the whole batch of N instances."""
    rows = []
    for order, (machine, version, run, filename, label) in enumerate(specs):
        d = load_estimates(machine, version, run, filename)
        if d.empty:
            print(f"Skipping missing: {machine}/{version}/{run}/{filename}")
            continue
        for pipeline, p in d.groupby("pipeline", sort=False):
            usage = p["conc_cpu_usage"].iloc[0]
            rows.append(
                {
                    "Machine": machine.capitalize(),
                    "Pipeline": pipeline,
                    "Run": label,
                    "_order": order,
                    "n": len(p),
                    "CPU util. [%]": f"{100 * usage / MACHINE_CORES[machine]:.1f}",
                    "Requested cores [%]": f"{100 * p['cpu_scale'].iloc[0]:.1f}",
                    "Runtime [h]": fmt_mean_sd(p["runtime[s]"] / 3600),
                    "Energy [Wh]": fmt_mean_sd(p["energy_consumption[Wh]"]),
                    "CPU [Wh]": fmt_mean_sd(p["energy_consumption CPU[Wh]"]),
                    "Mem. [Wh]": fmt_mean_sd(p["energy_consumption memory[Wh]"]),
                    "RAPL-cpu-prop [Wh]": fmt_mean_sd(p["rapl_prop[Wh]"]),
                    "WM-prop [Wh]": fmt_mean_sd(p["wm_prop[Wh]"]),
                    "CPU err. vs. RAPL-cpu-prop [%]": fmt_mean_sd(
                        p["err_rapl_prop[%]"]
                    ),
                    "Tot. err. vs. WM-prop [%]": fmt_mean_sd(p["err_wm_prop[%]"]),
                    "Mem. err. vs. RAPL-mem-prop [%]": fmt_mean_sd(
                        p["err_rapl_mem_prop[%]"]
                    ),
                }
            )
    out = pd.DataFrame(rows)
    rank = {p: i for i, p in enumerate(PIPELINE_ORDER)}
    out["_rank"] = out["Pipeline"].map(rank)
    return with_nf_core_prefix(
        out.sort_values(["Machine", "_rank", "_order"])
        .drop(columns=["_rank", "_order"])
        .reset_index(drop=True)
    )


# ── 1.2 Machine-specific calibration and comparison to Ichnos+ ───────────────

CALIBRATION_COLUMNS = {
    "cpu_tdp": "CPU: TDP (default) vs. RAPL-cpu-prop [%]",
    "cpu_linear": "CPU: linear fit (calibrated) vs. RAPL-cpu-prop [%]",
    "cpu_ichnos": "CPU: Ichnos+ (linear) vs. RAPL-cpu-total [%]",
    "mem_default": "Mem: default constant vs. RAPL-mem-prop [%]",
    "mem_machine": "Mem: machine-specific constant vs. RAPL-mem-prop [%]",
}


def _build_calibration_table(keys, specs, all_runs_mape):
    """Errors (mean ± SD over the replicates) per machine, pipeline and run
    for every run in `specs`, restricted to the columns `keys` of
    CALIBRATION_COLUMNS. Each machine ends with a Macro-MAPE row for the
    single runs (quoted in the text) and, with `all_runs_mape`, one for all
    runs (replicates of a pipeline pooled across run types, as in
    plot_calibration_figure)."""
    columns = {key: CALIBRATION_COLUMNS[key] for key in keys}
    rows, frames = [], {key: [] for key in columns}
    for order, (machine, version, run, filename, label) in enumerate(specs):
        tdp = load_estimates(machine, version, run, filename)
        if tdp.empty:
            print(f"Skipping missing: {machine}/{version}/{run}/{filename}")
            continue
        tdp = add_machine_specific_memory(tdp)
        sources = {
            "cpu_tdp": (tdp, "err_rapl_prop[%]"),
            "cpu_linear": (
                load_estimates(machine, version, run, LINEAR_FILE),
                "err_rapl_prop[%]",
            ),
            "cpu_ichnos": (
                load_estimates(machine, version, run, ICHNOS_LINEAR_FILE),
                "err_rapl_total[%]",
            ),
            "mem_default": (tdp, "err_rapl_mem_prop[%]"),
            "mem_machine": (tdp, "err_mem_machine_const[%]"),
        }
        sources = {key: sources[key] for key in keys}
        for key, (frame, col) in sources.items():
            if not frame.empty:
                frames[key].append(
                    frame.assign(run_label=label)[_KEYS + ["run_label", col]]
                )
        for pipeline in tdp["pipeline"].unique():
            row = {
                "Machine": machine,
                "Pipeline": pipeline,
                "Run": label,
                "_order": order,
            }
            for key, (frame, col) in sources.items():
                values = (
                    frame.loc[frame["pipeline"] == pipeline, col]
                    if not frame.empty
                    else pd.Series(dtype=float)
                )
                row[columns[key]] = fmt_mean_sd(values)
            rows.append(row)

    table = pd.DataFrame(rows)
    rank = {p: i for i, p in enumerate(PIPELINE_ORDER)}
    table["_rank"] = table["Pipeline"].map(rank)
    table = table.sort_values(["Machine", "_rank", "_order"]).drop(
        columns=["_rank", "_order"]
    )

    def _macro(machine, single_only):
        out = {
            "Machine": machine,
            "Pipeline": "Macro-MAPE",
            "Run": "single runs" if single_only else "all runs",
        }
        for key, label in columns.items():
            if not frames[key]:
                out[label] = "-"
                continue
            d = pd.concat(frames[key], ignore_index=True)
            if single_only:
                d = d[d["run_label"] == "single"]
            col = next(c for c in d.columns if c.endswith("[%]"))
            value = mape_by_machine(d, col).get(machine, np.nan)
            out[label] = "-" if pd.isna(value) else f"{value:.1f}"
        return out

    out_rows = []
    for machine, group in table.groupby("Machine", sort=True):
        out_rows.extend(group.to_dict("records"))
        out_rows.append(_macro(machine, single_only=True))
        if all_runs_mape:
            out_rows.append(_macro(machine, single_only=False))
    out = pd.DataFrame(out_rows)
    out["Machine"] = out["Machine"].str.capitalize()
    return with_nf_core_prefix(out)


def build_calibration_table(specs=ALL_RUNS_TDP_SPECS):
    """Table S9, machine-specific calibration: CPU (TDP default vs. linear
    fit, both vs. RAPL-cpu-prop) and memory (default vs. machine-specific
    constant, both vs. RAPL-mem-prop; Firefly only, where RAPL reports
    DRAM). One row per machine, pipeline and run type; Macro-MAPE rows for the
    single runs and for all runs."""
    return _build_calibration_table(
        ["cpu_tdp", "cpu_linear", "mem_default", "mem_machine"],
        specs,
        all_runs_mape=True,
    )


def build_ichnos_comparison_table(specs=ALL_RUNS_TDP_SPECS):
    """Comparison to Ichnos+: nf-co2footprint's linear fit (vs. RAPL-cpu-prop)
    next to Ichnos+'s linear fit (vs. RAPL-cpu-total, its single-user
    assumption). One row per machine, pipeline and run type, including the
    parallel runs, where applying Ichnos+ is a hypothetical use outside its
    intended one. Macro-MAPE rows for the single runs only."""
    return _build_calibration_table(
        ["cpu_linear", "cpu_ichnos"], specs, all_runs_mape=False
    )


# ── MAPE summaries and data behind the figures ───────────────────────────────


def mape_by_machine(estimates, err_col):
    """Macro-averaged MAPE per machine: mean absolute error per pipeline,
    averaged over that machine's pipelines."""
    per_pipeline = (
        estimates.dropna(subset=[err_col])
        .groupby(["machine", "pipeline"])[err_col]
        .apply(lambda s: s.abs().mean())
    )
    return per_pipeline.groupby("machine").mean()


def build_mape_summary(comparisons):
    """MAPE of a baseline and a candidate model per machine (no average over
    machines). `comparisons`: list of
    (comparison name, (baseline label, frame, err_col),
    (candidate label, frame, err_col)). Reduction = baseline - candidate."""
    rows = []
    for name, (base_label, base, base_col), (cand_label, cand, cand_col) in comparisons:
        base_mape = mape_by_machine(base, base_col)
        cand_mape = mape_by_machine(cand, cand_col)
        machines = base_mape.index.intersection(cand_mape.index)
        per_machine = [(m, base_mape[m], cand_mape[m]) for m in machines]
        for machine, b, c in per_machine:
            rows.append(
                {
                    "Comparison": name,
                    "Machine": machine,
                    "Baseline": base_label,
                    "Baseline MAPE [%]": round(b, 1),
                    "Candidate": cand_label,
                    "Candidate MAPE [%]": round(c, 1),
                    "Reduction [pp]": round(b - c, 1),
                    "Reduction [%]": round(100 * (1 - c / b), 1),
                }
            )
    return pd.DataFrame(rows)


def load_parallel_errors(machine="ramses", pipeline="taxprofiler", runs=PARALLEL_RUNS):
    """Per-replicate CPU errors of the linear-fit plugin (vs. RAPL-cpu-prop)
    and Ichnos+ (vs. RAPL-cpu-total) for 1..N concurrent instances, in long
    format: instances, model ("Linear fit" / "Ichnos+"), err_pct."""
    frames = []
    for n_instances, (run, version) in enumerate(runs.items(), start=1):
        for model, filename, err_col in [
            ("Linear fit", LINEAR_FILE, "err_rapl_prop[%]"),
            ("Ichnos+", ICHNOS_LINEAR_FILE, "err_rapl_total[%]"),
        ]:
            d = load_estimates(machine, version, run, filename)
            d = d[d["pipeline"] == pipeline]
            frames.append(
                pd.DataFrame(
                    {
                        "instances": n_instances,
                        "model": model,
                        "err_pct": d[err_col].to_numpy(),
                    }
                )
            )
    return pd.concat(frames, ignore_index=True)


def load_run_power(machine, run_label="single", specs=ALL_RUNS_TDP_SPECS):
    """Average power per run of `machine` whose spec label is `run_label`:
    measured RAPL-cpu-prop and the linear-fit plugin estimate, each energy
    divided by the RAPL measurement window and averaged over the repeats,
    with the run's CPU utilization and reserved share [%]."""
    rows = []
    for m, version, run, _, label in specs:
        if m != machine or label != run_label:
            continue
        d = load_estimates(machine, version, run, LINEAR_FILE)
        hours = d["runtime[s]"] / 3600
        d = d.assign(
            measured_w=d["rapl_prop[Wh]"] / hours,
            linear_w=d["energy_consumption CPU[Wh]"] / hours,
        )
        for pipeline, g in d.groupby("pipeline"):
            rows.append(
                {
                    "machine": machine,
                    "pipeline": pipeline,
                    "utilization_pct": 100
                    * g["conc_cpu_usage"].iloc[0]
                    / MACHINE_CORES[machine],
                    "reserved_pct": 100 * g["cpu_scale"].iloc[0],
                    "measured_w": g["measured_w"].mean(),
                    "linear_w": g["linear_w"].mean(),
                }
            )
    return pd.DataFrame(rows)


def load_memory_error_data(specs=ALL_RUNS_TDP_SPECS):
    """Per-replicate memory error vs. RAPL-mem-prop of the default and the
    machine-specific memory constant, for every run in `specs` with a RAPL
    memory reference, in long format like load_cpu_usage_vs_error_data:
    model ("Default constant" / "Machine-specific constant"), requested
    memory [%] (mean requested concurrent memory / machine memory, the
    scale behind RAPL-mem-prop) and err_pct."""
    frames = []
    for machine, version, run, filename, _ in specs:
        d = load_estimates(machine, version, run, filename)
        if d.empty or d["rapl_mem_prop[Wh]"].isna().all():
            continue
        d = add_machine_specific_memory(d)
        d["version"] = version
        d["mem_share_pct"] = 100 * d["mem_scale"]
        keep = ["machine", "version", "run", "pipeline", "replicate", "mem_share_pct"]
        for model, col in [
            ("Default constant", "err_rapl_mem_prop[%]"),
            ("Machine-specific constant", "err_mem_machine_const[%]"),
        ]:
            frames.append(d[keep].assign(model=model, err_pct=d[col]))
    return pd.concat(frames, ignore_index=True)


# ── 2. Overhead ───────────────────────────────────────────────────────────────


def build_plugin_overhead_table(machine="ramses", version="4.9"):
    """Mean runtime and total energy with vs. without the plugin enabled
    (`standard` vs. `without-plugin` runs), as % change."""

    def _load(run, filename):
        return read_summary(machine, version, run, filename)

    def _change(with_plugin, without, col, pipeline):
        w = with_plugin.loc[with_plugin["pipeline"] == pipeline, col].mean()
        wo = without.loc[without["pipeline"] == pipeline, col].mean()
        return f"{100 * (w - wo) / wo:+.1f}%"

    wm_w = _load("standard", "summary_wattmeter_runs.tsv")
    wm_wo = _load("without-plugin", "summary_wattmeter_runs.tsv")
    rapl_w = _load("standard", "summary_rapl_runs.tsv")
    rapl_wo = _load("without-plugin", "summary_rapl_runs.tsv")
    rows = [
        {
            "Pipeline": pipeline,
            "Runtime [%]": _change(wm_w, wm_wo, "runtime[s]", pipeline),
            "RAPL-cpu-total [%]": _change(
                rapl_w, rapl_wo, "total_energy_consumption[Wh]", pipeline
            ),
            "WM-total [%]": _change(
                wm_w, wm_wo, "total_energy_consumption[Wh]", pipeline
            ),
        }
        for pipeline in sorted(wm_w["pipeline"].unique())
    ]
    return with_nf_core_prefix(sort_pipelines(pd.DataFrame(rows)))


# ── 3. Model coverage ─────────────────────────────────────────────────────────


def _load_ro_crate_session_energy(path, tdp_per_core=None):
    """(total, total CPU, total memory, head, head CPU, head memory) energy
    [Wh] from a live RO-Crate co2footprint_data_*.json, whose `hasPart` list
    separates the Nextflow head job from the per-task energy. None if there
    is no head-job entry.

    With `tdp_per_core` [W], the CPU energy (and so the totals) is rescaled
    from the power draw the live plugin used (`powerdraw_cpu` in the file;
    for a CPU missing from its table, the plugin's generic fallback) to this
    value, as the post-runs do. Memory energy is unchanged."""
    d = json.loads(Path(path).read_text())
    scale = 1.0 if tdp_per_core is None else tdp_per_core / d["powerdraw_cpu"]["value"]

    def _components(entry):
        total = entry["energy_consumption"]["value"]
        cpu = entry["raw_energy_processor"]["value"]
        return (
            total + cpu * (scale - 1),
            cpu * scale,
            entry["raw_energy_memory"]["value"],
        )

    head = next(
        (
            p
            for p in d.get("hasPart", [])
            if p.get("process", {}).get("value") == "head job"
        ),
        None,
    )
    if head is None:
        return None
    return _components(d) + _components(head)


def build_head_overhead_table(machines=("ramses", "firefly"), version="4.9", run="standard"):
    """Share of session energy attributed to pipeline tasks (coverage) vs.
    the Nextflow head job, from the live session files of each machine. CPU energy is
    rescaled to the machine's `tdp_per_core` (machine_config.json), the value
    the post-run tables use; the Firefly CPU is not in the plugin's table, so
    the live files used its 11.41 W fallback (~5% more CPU energy)."""
    rows = []
    for machine in machines:
        tdp_per_core = json.loads(
            (BASE / machine / "machine_config.json").read_text()
        )["tdp_per_core"]
        for pipeline_dir in sorted(
            (BASE / machine / version / run / "pipelines").iterdir()
        ):
            if pipeline_dir.name == "demo" or not pipeline_dir.is_dir():
                continue
            parsed = [
                r
                for f in sorted(pipeline_dir.glob("co2footprint_data_*.json"))
                if (r := _load_ro_crate_session_energy(f, tdp_per_core)) is not None
            ]
            if not parsed:
                continue
            total, _, _, head, _, _ = (np.array(x) for x in zip(*parsed))

            def _coverage(head_part, total_part):
                return fmt_mean_sd(100 * (total_part - head_part) / total_part)

            rows.append(
                {
                    "Machine": machine.capitalize(),
                    "Pipeline": pipeline_dir.name,
                    "n": len(total),
                    "Head job [Wh]": fmt_mean_sd(head),
                    "Coverage [%]": _coverage(head, total),
                }
            )
    return with_nf_core_prefix(sort_pipelines(pd.DataFrame(rows)))
