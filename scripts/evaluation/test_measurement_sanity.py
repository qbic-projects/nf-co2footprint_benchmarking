"""
Sanity checks on the raw measurement files in out/measurements.

Run from the repo root with:
    uv run python -m pytest scripts/evaluation/test_measurement_sanity.py -q

Set MEASUREMENT_ROOT to check a different directory.
"""

import os
from pathlib import Path

import pytest

from scripts.evaluation.measurement_sanity import CHECKS, RUN_CHECKS, run_checks, run_dirs

ROOT = Path(os.environ.get("MEASUREMENT_ROOT", "out/measurements"))
RUNS = run_dirs(ROOT)


@pytest.fixture(
    scope="session", params=RUNS, ids=[run.relative_to(ROOT).as_posix() for run in RUNS]
)
def results(request):
    return run_checks(request.param)


@pytest.mark.parametrize("check", [name for name, _ in CHECKS + RUN_CHECKS])
def test_measurement_sanity(results, check):
    problems = results[check]
    assert not problems, f"{len(problems)} problem(s), first: {problems[:3]}"
