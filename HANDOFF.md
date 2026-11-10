# Handoff

Branch: `chore/evaluate-4.9` (from `main`, after PR #29 was merged). Date: 2026-11-11.

## Goal

Clean up and document the new 4.9 measurements (Ramses, Firefly) so they can be evaluated for the paper. Make the repo workflow (benchmark, check, post-run, summaries, plots) clear and consistent.

## State

Done, staged, **not committed** (the user commits):
- Leftover `ichnos_*` of two failed Firefly runs deleted (already committed, 9ae3785).
- 4.9 post-runs (TDP + linear fit) redone for all Ramses and Firefly runs with nf-co2footprint 1.4.1 on Nextflow 26.04.9; summaries rebuilt for every 4.9 experiment (Firefly new, Ramses `detaxizer-memory-optimized` new, idle files copied from the archive). `scripts/calculation/post_run.py` got `--plugin-id`.
- `out/measurements/KNOWN_ISSUES.md` (4.9 problems) and `out/measurements/RUNS_4.9.md` (settings per experiment) written.
- `out/bak/` and `old/` merged into `out/archive/{failed,old}/` with a README; notes on pre-4.9 data in `out/archive/old/OLD_DATA_NOTES.md`.
- README: new "Workflow" section with one command per step; `Benchmarking.md` rewritten; `run_post_run.sh` is now generic (`<machine> <version> [plugin_id]`); `run_ichnos.sh` deleted; `testpaths = ["scripts"]` in `pyproject.toml`; five empty `scripts/*` dirs removed.
- `measurement_sanity.py`: new checks (wattmeter gaps > 5 s, post-run plugin version, 3 idle sets, equal summary row counts).

Test status (`pytest scripts`, 4.9 only): 3 failures, all known: Firefly taxprofiler 2026-11-06_10-09-29 and 15-20-57 have no RAPL values; 10 Firefly runs have a start-of-file wattmeter gap; 2 Ramses parallel-2 runs have a truncated wattmeter. Older versions (4.1 to 4.6) fail 15 checks (missing reports, memory mismatches, one OOM task); not looked into.

## Decisions

- Old data (before 4.9) will be deleted later by the user; do not fix it. Notes for it are in `out/archive/old/`.
- Post-runs use Nextflow 26.04.9, not 26.10.0: 26.10.0 `postRun` fails with plugin 1.4.1 (`PluginExecAware.exec`).
- Raw measurement files stay unchanged (including the odd timestamp row in `wattmeter_2026-10-17_00-33-24.tsv`).
- Rejected: changing the summarizer to integrate real time differences (not requested).
- `dependencies/WattMeter/measure/nextflow.config` is an old example config (plugin 1.0.0) inside a git submodule; unused, not touched.

## Next steps

1. User commits (two commits suggested: code/docs/archive first, then `out/measurements/ramses` and `out/measurements/firefly`) and pushes.
2. Decide on remaining cleanup candidates (not done): `scripts/evaluation/summary_stats.py` + its test (used only by the test), `assets/demo_run.yaml`, `experiments_test.yaml`, `pipelines.yaml`, `scripts/visualization/{report_screenshot_figure,ci_energy_memory_plot}.py`, `scripts/measurement/run_turbostress.sh`, the ~1500 commented lines of `assets/4.9.yaml`, track `uv.lock` (currently gitignored).
3. Investigate open data questions: why two Firefly runs have no RAPL counters (probably `perf_event_paranoid`), why the Ramses wattmeter stopped early on 2026-10-28, the higher power in Ramses rnaseq run 2026-10-15_10-02-59, and the first Firefly idle RAPL value (3.17 kJ vs about 2.95 kJ).

## Traps

- Never run `git commit`, `push`, `merge`; the user does. Stage and give commands.
- Run commands from the repo root with `uv run python -m ...`. Post-runs need `NXF_VER=26.04.9`.
- Summaries need a `background/` folder in the experiment; `summarize -d` skips folders without it.
- Do not read `.env` files. Do not run `benchmark.py` (needs the remote machine and wattmeter).
- Plain `pytest` collects only `scripts/` now; the `dependencies/ichnos` tests do not run.
