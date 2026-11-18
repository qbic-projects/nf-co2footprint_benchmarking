# Handoff

Date: 2026-11-18. Repo: EnergyMeasurements (qbic-projects).

## Goal

Evaluate and document the new 4.9 energy measurements (Ramses, Firefly) for the paper, and keep the repo workflow (benchmark, check, post-run, summaries, plots) clear. PR #32 (`chore/evaluate-4.9`) is merged into `main`.

## State

Done and merged (PR #32):
- 4.9 post-runs redone with nf-co2footprint 1.4.1 on Nextflow 26.04.9; summaries rebuilt; `KNOWN_ISSUES.md`, `RUNS_4.9.md`, README "Workflow" section, `Benchmarking.md`, archive in `out/archive/`, extra checks in `measurement_sanity.py`, figure `out/figures/cpu_usage_vs_error_4.9.pdf`. `Benchmarking.md` `device_address` wording was fixed and pushed.

Done but NOT committed (staged on `chore/evaluate-4.9`, which is already merged; the user wants a new branch off `origin/main`):
- `scripts/visualization/ci_energy_memory_plot.py`: legend labels "Requested"/"Recommended" (were Allocated/Hypothetical), top row energy in Wh (was kWh), one `LINE_WIDTH = 1.8` for all step lines, legend in panel (d) moved clear of the curves.
- `out/figures/CI-Energy_Memory_optimization.pdf` and `.png` regenerated from Ramses `4.3/heavy` (`co2footprint_data_2026-07-13_10-27-00.json`, left) and `4.4/heavy` (`co2footprint_data_2026-07-15_09-42-39.json`, right). PNG checked visually; PDF not viewed (no PDF renderer here).
- This `HANDOFF.md` (unstaged).

Open (not done):
- Buggy 4.9 runs probably need a rerun (see `out/measurements/KNOWN_ISSUES.md`): Ramses `taxprofiler-memory-optimized-parallel-2` 2026-10-28_06-01-40/41 (truncated wattmeter); Firefly taxprofiler 2026-11-06_10-09-29 and 15-20-57 (no RAPL); Firefly start-of-file wattmeter gaps; Ramses rnaseq standard 2026-10-15_10-02-59 (about 10% higher power/energy, cause unknown). After reruns: rebuild post-runs and summaries, regenerate `cpu_usage_vs_error_4.9`.
- Only that one figure uses 4.9 data; all other paper figures and tables use 4.1 to 4.6.
- Ruff: `except Exception` (BLE001) in `ci_energy_memory_plot.py:443`, existed before.
- Local `AGENTS.md` and `CLAUDE.md` exist in the repo root on purpose; they are personal and hidden via `.git/info/exclude`, never commit them.
- Root disk was 99% full (now 80%); `claude update` had failed with ENOSPC. Retry `claude update`.

## Decisions

- Old data (before 4.9) will be deleted later by the user; do not fix it.
- Post-runs use Nextflow 26.04.9, because 26.10.0 `postRun` fails with plugin 1.4.1.
- Raw measurement files stay unchanged.
- `AGENTS.md`/`CLAUDE.md` are not committed (shared repo; they contain the personal global setup). A PR for them was opened and deleted.
- Top-row energy is now Wh, not kWh as in the nf-co2footprint report, so both rows share a unit.

## Next steps

1. Move the staged figure changes to a new branch and open a PR (the user runs these): `git fetch origin && git switch -c fix/ci-memory-figure-labels origin/main`, commit, push, `gh pr create --base main`. Include `HANDOFF.md` only if wanted.
2. Rerun the buggy 4.9 runs, then post-runs, summaries and `cpu_usage_vs_error_4.9`.
3. Investigate open data questions: missing RAPL on two Firefly runs, early wattmeter stop on 2026-10-28, higher power in the rnaseq run, first Firefly idle RAPL value (3.17 kJ vs about 2.95 kJ).

## Traps

- Never run `git commit`, `push`, `merge`, `gh pr create`; the user does. Stage and give commands.
- Run commands from the repo root with `uv run python -m ...`; post-runs need `NXF_VER=26.04.9`.
- Tests (`test_paper_consistency`, visualization tests) rewrite tracked figure PDFs (metadata only); `git restore` them unless intended.
- Do not read `.env`. Do not run `benchmark.py` (needs the remote machine and wattmeter).
- Plain `pytest` collects only `scripts/`.
