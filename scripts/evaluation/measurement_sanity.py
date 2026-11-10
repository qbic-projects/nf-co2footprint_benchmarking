"""
Sanity checks on the raw measurement files in out/measurements.

Every pipeline run must produce one file of each kind per timestamp, the
numbers in the plugin and Nextflow traces must agree, no task may have failed,
the tables must be fully filled, the RAPL files must hold parsable counters,
the three timing sources must cover roughly the same span, the wattmeter must
have no long gaps, the post-run configs must use the plugin version of the live
run, and every run needs three idle measurements and equally long summaries.

Run the checks from pytest (scripts/evaluation/test_measurement_sanity.py)
or as a log-only report from scripts/benchmark.py via ``sanity_report``.
"""

import json
import re
from pathlib import Path

import pandas as pd

from scripts.logging.logging import logger
from scripts.summarization.summarize import scale_time

KINDS = {
    "provenance": ("co2footprint_data_", ".json"),
    "report": ("co2footprint_report_", ".html"),
    "co2footprint_trace": ("co2footprint_trace_", ".txt"),
    "execution_trace": ("execution_trace_", ".txt"),
    "rapl": ("rapl_energy_", ".txt"),
    "wattmeter": ("wattmeter_", ".tsv"),
}
SEPARATORS = {
    "co2footprint_trace": "\t",
    "execution_trace": ",",
    "wattmeter": "\t",
}
TIMESPAN_RTOL = 0.01
TIMESPAN_ATOL_S = 60.0
JOULES = re.compile(r"([\d,]+(?:\.\d+)?)\s+Joules\s+\S+")
ELAPSED = re.compile(r"([\d.]+)\s+seconds time elapsed")
DURATION_PART = re.compile(r"^(\d+(?:\.\d+)?)(ms|s|min|h)$")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}")


# ── Layout ─────────────────────────────────────────────────────────────────────


def run_dirs(root):
    """All run directories below root; root may itself be one."""
    root = Path(root)
    if (root / "pipelines").is_dir():
        return [root]
    return sorted(path.parent for path in root.rglob("pipelines") if path.is_dir())


def pipeline_dirs(run_dir):
    """The pipeline directories of one run (nested post_run/ichnos dirs excluded)."""
    return sorted(
        path for path in (Path(run_dir) / "pipelines").iterdir() if path.is_dir()
    )


def measurement_files(pipeline_dir):
    """Map kind -> timestamp -> file for the flat measurement files."""
    files = {kind: {} for kind in KINDS}
    for path in Path(pipeline_dir).iterdir():
        if not path.is_file():
            continue
        for kind, (prefix, suffix) in KINDS.items():
            if path.name.startswith(prefix) and path.name.endswith(suffix):
                # some runs prefix the timestamp with the pipeline name
                # (wattmeter_taxprofiler_<ts>.tsv)
                match = TIMESTAMP.search(path.name)
                if match:
                    files[kind][match[0]] = path
    return files


# ── Readers ────────────────────────────────────────────────────────────────────


def _read_table(path, separator):
    return pd.read_csv(path, sep=separator, dtype=str, keep_default_na=False)


def _provenance_tasks(path):
    """The task records of a provenance JSON (nodes marked workflowLevel "task")."""
    tasks = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("workflowLevel", {}).get("value") == "task":
                tasks.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(json.loads(Path(path).read_text()))
    return tasks


def _value(entry):
    """A provenance field as plain value (fields are {"value": ...} dicts)."""
    return entry.get("value") if isinstance(entry, dict) else entry


def _duration_s(text):
    """Seconds of a plugin duration such as "1min 9s 617ms"."""
    total = 0.0
    for part in text.split():
        match = DURATION_PART.match(part)
        if not match:
            return None
        total += scale_time(float(match[1]), match[2], "s")
    return total


def _memory_matches(printed, raw_bytes):
    """Whether a plugin memory string ("12.88 GB", "12 GB") denotes raw_bytes."""
    parts = printed.split()
    if len(parts) != 2:
        return False
    try:
        float(parts[0])
        raw = float(raw_bytes)
    except ValueError:
        return False
    return f"{raw / 1e9:.2f}".rstrip("0").rstrip(".") == parts[0]


# ── Checks ─────────────────────────────────────────────────────────────────────


def check_file_sets(pipeline_dir):
    """One file of each kind per timestamp."""
    files = measurement_files(pipeline_dir)
    problems = [f"no {kind} files" for kind, stamps in files.items() if not stamps]
    for stamp in sorted(set().union(*files.values())):
        missing = [kind for kind, stamps in files.items() if stamp not in stamps]
        if missing:
            problems.append(f"{stamp}: missing {', '.join(missing)}")
    return problems


def check_trace_numbers(pipeline_dir):
    """Plugin trace and execution trace report the same numbers per task."""
    files = measurement_files(pipeline_dir)
    plugin, execution = files["co2footprint_trace"], files["execution_trace"]
    problems = []
    for stamp in sorted(set(plugin) & set(execution)):
        co2 = _read_table(plugin[stamp], SEPARATORS["co2footprint_trace"])
        exe = _read_table(execution[stamp], SEPARATORS["execution_trace"]).set_index(
            "task_id"
        )
        if sorted(co2["task_id"]) != sorted(exe.index):
            problems.append(f"{stamp}: task ids differ")
            continue
        for _, row in co2.iterrows():
            task = exe.loc[row["task_id"]]
            seconds = _duration_s(row["realtime"])
            # A FAILED task carries no %cpu or realtime in the execution trace ("-").
            if task["realtime"] != "-" and (
                seconds is None or abs(seconds - float(task["realtime"]) / 1000) > 1e-3
            ):
                problems.append(f"{stamp}: task {row['task_id']} realtime differs")
            if task["%cpu"] != "-" and float(row["%cpu"].split()[0]) != float(
                task["%cpu"]
            ):
                problems.append(f"{stamp}: task {row['task_id']} %cpu differs")
            if task["memory"] != "-" and not _memory_matches(
                row["memory"], task["memory"]
            ):
                problems.append(f"{stamp}: task {row['task_id']} memory differs")
    return problems


def check_task_counts(pipeline_dir):
    """Provenance, plugin trace and execution trace hold the same tasks, stable across runs."""
    files = measurement_files(pipeline_dir)
    plugin, execution = files["co2footprint_trace"], files["execution_trace"]
    provenance = files["provenance"]
    problems = []
    counts = {}
    for stamp in sorted(set(plugin) & set(execution) & set(provenance)):
        tasks = _provenance_tasks(provenance[stamp])
        co2 = _read_table(plugin[stamp], SEPARATORS["co2footprint_trace"])
        exe = _read_table(execution[stamp], SEPARATORS["execution_trace"])
        # A failed attempt is retried under a new task id, so the number of
        # distinct process names is what must stay stable across replicates.
        counts[stamp] = exe["name"].nunique()
        sources = {
            "provenance": len(tasks),
            "plugin trace": len(co2),
            "execution trace": len(exe),
        }
        if len(set(sources.values())) != 1:
            problems.append(f"{stamp}: task counts {sources}")
            continue
        if not _same_task_sets(tasks, co2, exe):
            problems.append(
                f"{stamp}: task ids or statuses differ between provenance and traces"
            )
    if len(set(counts.values())) > 1:
        problems.append(f"number of tasks varies across runs: {counts}")
    return problems


def _same_task_sets(tasks, co2, exe):
    """Whether provenance, plugin trace and execution trace hold the same (id, status) pairs."""

    def pairs(rows, get_id, get_status):
        return sorted((str(get_id(row)), get_status(row)) for row in rows)

    return (
        pairs(
            tasks, lambda t: _value(t.get("task_id")), lambda t: _value(t.get("status"))
        )
        == pairs(co2.to_dict("records"), lambda r: r["task_id"], lambda r: r["status"])
        == pairs(exe.to_dict("records"), lambda r: r["task_id"], lambda r: r["status"])
    )


def check_no_empty_cells(pipeline_dir):
    """No table has an empty cell ("-" placeholders are fine)."""
    files = measurement_files(pipeline_dir)
    problems = []
    for kind, separator in SEPARATORS.items():
        for stamp, path in sorted(files[kind].items()):
            table = _read_table(path, separator)
            empty = sorted(
                {column for column in table.columns if (table[column] == "").any()}
            )
            if empty:
                problems.append(
                    f"{stamp}: {kind} has empty cells in {', '.join(empty)}"
                )
    return problems


def check_no_failures(pipeline_dir):
    """No task of the run failed."""
    problems = []
    for stamp, path in sorted(
        measurement_files(pipeline_dir)["execution_trace"].items()
    ):
        table = _read_table(path, SEPARATORS["execution_trace"])
        failed = table[table["status"] != "COMPLETED"]
        for _, task in failed.iterrows():
            problems.append(
                f"{stamp}: task {task['task_id']} {task['name']} "
                f"{task['status']} (exit {task['exit']})"
            )
    return problems


def check_rapl(pipeline_dir):
    """Every RAPL counter is a Joules number and the elapsed time is parsable."""
    problems = []
    for stamp, path in sorted(measurement_files(pipeline_dir)["rapl"].items()):
        text = Path(path).read_text()
        counters = [float(value.replace(",", "")) for value in JOULES.findall(text)]
        elapsed = ELAPSED.findall(text)
        if not counters:
            problems.append(f"{stamp}: no Joules counters")
        if len(elapsed) != 1:
            problems.append(f"{stamp}: {len(elapsed)} elapsed-time lines")
        elif float(elapsed[0]) <= 0:
            problems.append(f"{stamp}: non-positive elapsed time")
    return problems


def check_timespans(pipeline_dir):
    """Wattmeter, RAPL and provenance spans cover roughly the same time."""
    files = measurement_files(pipeline_dir)
    problems = []
    for stamp in sorted(
        set(files["wattmeter"]) & set(files["rapl"]) & set(files["provenance"])
    ):
        spans = {
            "wattmeter": _wattmeter_span(files["wattmeter"][stamp]),
            "rapl": _rapl_span(files["rapl"][stamp]),
            "provenance": _provenance_span(files["provenance"][stamp]),
        }
        known = {name: span for name, span in spans.items() if span is not None}
        if len(known) < 3:
            problems.append(
                f"{stamp}: no timespan from {', '.join(n for n in spans if n not in known)}"
            )
            continue
        spread = max(known.values()) - min(known.values())
        if spread > max(TIMESPAN_RTOL * max(known.values()), TIMESPAN_ATOL_S):
            problems.append(
                f"{stamp}: timespans differ by {spread:.0f}s { ({k: round(v) for k, v in known.items()}) }"
            )
    return problems


def _wattmeter_span(path):
    stamps = pd.to_datetime(
        _read_table(path, SEPARATORS["wattmeter"])["timestamp"], format="ISO8601"
    )
    return (
        None if len(stamps) < 2 else (stamps.iloc[-1] - stamps.iloc[0]).total_seconds()
    )


def _rapl_span(path):
    elapsed = ELAPSED.findall(Path(path).read_text())
    return float(elapsed[0]) if len(elapsed) == 1 else None


def _provenance_span(path):
    data = json.loads(Path(path).read_text())
    start, complete = _value(data.get("start")), _value(data.get("complete"))
    if not start or not complete:
        return None
    return (pd.Timestamp(complete) - pd.Timestamp(start)).total_seconds()


MAX_WATTMETER_GAP_S = 5.0
IDLE_SETS = 3
PLUGIN_ID = re.compile(r"id\s+'nf-co2footprint@([^']+)'")


def check_wattmeter_gaps(pipeline_dir):
    """No gap between two wattmeter samples is longer than MAX_WATTMETER_GAP_S."""
    problems = []
    for stamp, path in sorted(measurement_files(pipeline_dir)["wattmeter"].items()):
        times = pd.to_datetime(
            _read_table(path, SEPARATORS["wattmeter"])["timestamp"], format="ISO8601"
        )
        gaps = times.diff().dt.total_seconds()
        long = gaps[gaps > MAX_WATTMETER_GAP_S]
        if len(long):
            problems.append(
                f"{stamp}: {len(long)} gap(s) over {MAX_WATTMETER_GAP_S:.0f} s, "
                f"longest {long.max():.0f} s at row {long.idxmax()}"
            )
    return problems


def check_post_run_plugin(pipeline_dir):
    """The post-run configs use the plugin version that the live run reported."""
    pipeline_dir = Path(pipeline_dir)
    live = set()
    for path in measurement_files(pipeline_dir)["provenance"].values():
        used = json.loads(Path(path).read_text())["prov:wasGeneratedBy"]["prov:used"]
        live.add(used["softwareVersion"])
    problems = []
    for config in sorted(pipeline_dir.glob("post_run*/post_run_*.config")):
        versions = set(PLUGIN_ID.findall(config.read_text()))
        if live and versions != live:
            problems.append(
                f"{config.parent.name}/{config.name}: plugin {sorted(versions)}, live run {sorted(live)}"
            )
    return problems


def check_idle(run_dir):
    """The run has IDLE_SETS idle measurements (Wattmeter + RAPL) in background/."""
    background = Path(run_dir) / "background"
    if not background.is_dir():
        return ["no background/ folder"]
    problems = []
    for pattern in ("wattmeter_*.tsv", "rapl_*.txt"):
        found = len(list(background.glob(pattern)))
        if found != IDLE_SETS:
            problems.append(f"{found} files {pattern}, expected {IDLE_SETS}")
    return problems


def check_summaries(run_dir):
    """The run has summaries, and all summary tables have the same number of rows."""
    summaries = Path(run_dir) / "summaries"
    tables = sorted(summaries.glob("summary_*.tsv")) if summaries.is_dir() else []
    if not tables:
        return ["no summary tables"]
    rows = {
        table.name: max(len(table.read_text().splitlines()) - 1, 0) for table in tables
    }
    if len(set(rows.values())) > 1:
        return [f"row counts differ: {rows}"]
    return []


CHECKS = [
    ("file sets", check_file_sets),
    ("trace numbers", check_trace_numbers),
    ("task counts", check_task_counts),
    ("no failures", check_no_failures),
    ("empty cells", check_no_empty_cells),
    ("rapl format", check_rapl),
    ("timespans", check_timespans),
    ("wattmeter gaps", check_wattmeter_gaps),
    ("post-run plugin", check_post_run_plugin),
]
# Checks of a whole run directory (idle measurements, summaries)
RUN_CHECKS = [
    ("idle measurements", check_idle),
    ("summaries", check_summaries),
]


# ── Report ─────────────────────────────────────────────────────────────────────


def run_checks(root):
    """Map check name -> problems for every run and pipeline below root (empty list = pass)."""
    root = Path(root)
    results = {name: [] for name, _ in CHECKS + RUN_CHECKS}
    for run in run_dirs(root):
        run_prefix = run.relative_to(root).as_posix()
        for name, check in RUN_CHECKS:
            problems = _run_check(check, run)
            results[name].extend(f"{run_prefix}: {problem}" for problem in problems)
        for pipeline_dir in pipeline_dirs(run):
            prefix = pipeline_dir.relative_to(root).as_posix()
            for name, check in CHECKS:
                problems = _run_check(check, pipeline_dir)
                results[name].extend(f"{prefix}: {problem}" for problem in problems)
    return results


def _run_check(check, pipeline_dir):
    """A crashing check counts as a failed check instead of aborting the report."""
    try:
        return check(pipeline_dir)
    except Exception as error:  # noqa: BLE001
        return [f"check crashed: {error}"]


def sanity_report(root):
    """Log each check's problems at DEBUG and a summary at INFO/WARNING; return overall success."""
    root = Path(root)
    if not run_dirs(root):
        logger.log(
            f"Measurement sanity checks: no measurements found below {root}",
            level="WARNING",
        )
        return False
    results = run_checks(root)
    for name, problems in results.items():
        state = f"FAIL ({len(problems)} problems)" if problems else "PASS"
        logger.log(f"Sanity check '{name}': {state}", level="DEBUG", verbosity=0)
        for problem in problems:
            logger.log(f"  {problem}", level="DEBUG", verbosity=0)

    passed = sum(1 for problems in results.values() if not problems)
    total = len(results)
    logger.log(
        f"Measurement sanity checks: {passed}/{total} passed, {total - passed} failed",
        level="INFO" if passed == total else "WARNING",
    )
    return passed == total
