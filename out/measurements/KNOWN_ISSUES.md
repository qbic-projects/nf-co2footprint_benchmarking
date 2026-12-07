# Known issues in the 4.9 measurements

Checked on 2026-11-09 (updated 2026-11-25 after the reruns and the `without-plugin` runs) for internal consistency only (traces, wattmeter, RAPL, idle), not against the experimental design. Causes marked "unknown" or "probable" are unconfirmed.

## Replaced by reruns

These runs had data problems and were rerun. The faulty runs are in `out/archive/failed/` (see `out/archive/README.md`) and are not part of the 4.9 data.

- **Ramses `taxprofiler-memory-optimized-parallel-2`, runs 2026-10-28_06-01-40/41:** the wattmeter stopped about 31-33 min before the pipeline ended. Rerun 2026-11-18.
- **Firefly taxprofiler 2026-11-06_10-09-29 and 15-20-57:** no RAPL values (`perf stat` counters `<not supported>`, cause unknown). Rerun 2026-11-11.
- **Ramses `without-plugin` taxprofiler and detaxizer, runs of 2026-11-19:** no RAPL values (`perf stat` counters `<not supported>`, cause unknown). Rerun 2026-11-23. The first taxprofiler run also drew about 130 W against about 97 W in the other two.
- **Ramses rnaseq `standard`, run 2026-10-15_10-02-59:** about 10% higher power and energy than the other repetitions for the same workload (median power 156 W vs 140 W), cause unknown. Rerun 2026-11-17; the three runs now agree (1295-1315 Wh Wattmeter).

## Use with care

- **Wattmeter gap at the start, Firefly 4.9 (10 of 12 runs).** One gap of 10-50 s at the very start of the file, before the first task. Affected: detaxizer 2026-11-05_16-11-22 (50 s), 17-54-53 (14 s), 19-39-24, 21-24-25, 23-09-39 and 2026-11-06_00-53-33 (15 s each); taxprofiler 2026-11-04_17-39-59 (15 s), 2026-11-04_22-50-20 (10 s), 2026-11-05_04-04-50 (11 s), 2026-11-05_09-16-57 (10 s). Not affected: the two taxprofiler reruns of 2026-11-11. Probable cause: `Recorder.py` skips readings that raise `TimeoutError`, likely while the Bluetooth link settles. The summarizer sums samples assuming 0.5 s spacing, so the missing seconds count as zero energy (under 0.5% of a run).
- **Live vs. post-run plugin results (Nextflow version, Firefly TDP).** The live runs used Nextflow 26.10.0 and the post-runs 26.04.9 (26.10.0 `postRun` fails with plugin 1.4.1). Checked on 2026-11-19: the plugin results are the same for both. Ramses live and post-run CPU, memory and total energy are identical for all 8 runs (0.000% difference). Firefly differs only in the CPU energy, by about -5.06% (memory is identical), because of the CPU power draw used. The plugin does not know the Firefly CPU (`Intel(R) Xeon(R) CPU E5-1650 v2 @ 3.50GHz`; its table has only the v4) and falls back to its generic default of 11.41 W per logical core (warning in every Firefly log). The correct value is 130 W / 12 threads = 10.833 W per core (`tdp_per_core` in `machine_config.json`; TDP confirmed against Intel's specification), and 10.833 / 11.41 = 0.9495 is exactly the CPU-energy ratio. **How it is handled:** the post-runs use the machine value, and all TDP and linear-fit results in the paper use the post-runs. The live Firefly files (`summary_plugin_runs.tsv`, live `co2footprint_data_*.json`) keep the fallback value and are used only for the coverage table, whose CPU energy is rescaled to the machine value (`build_head_overhead_table` in `scripts/evaluation/paper_tables.py`); its task energy then matches the post-run totals.
- **Shared meter in parallel runs.** The wattmeter files of parallel runs (`*-parallel-2/3/4`) record the whole machine, so the runs of one group see the same power draw. Per-run energy must be split between them.
- **Identical Ramses idle files.** All Ramses experiment folders contain byte-identical copies of the three idle measurements from 2026-10-29. They are not independent per experiment. The reruns (Firefly 11 Nov, Ramses 17-18 Nov) use the idle sets measured earlier (4 Nov and 29 Oct).
- **Fewer repetitions.** Ramses rnaseq memory-optimized has 1 run (2 in parallel-2), standard has 3. Ramses `without-plugin` rnaseq has 1 run (17 h), taxprofiler and detaxizer have 3.

## Notes, no action needed

- **Firefly usable memory.** Firefly has 128 GB, but only about 122 GB can currently be used. The memory calibration (stress-ng, RAPL `dram`, `dependencies/ichnos/data/ts/2026-12-07/memory.csv`) therefore ran with 122 GB as total memory, giving `mem_draw` = 0.0907 W/GB. The configs keep 128 GB as machine memory.

- **Timestamp without fractional seconds.** `ramses/4.9/taxprofiler-memory-optimized-parallel-4/pipelines/taxprofiler/wattmeter_2026-10-17_00-33-24.tsv` has one timestamp without fractional seconds. When reading raw wattmeter files, use `pd.to_datetime(..., format="ISO8601")`.
- **Wattmeter coverage.** In the 63 runs checked on 2026-11-09 the wattmeter started 31-303 s before the first task and ended 4-23 s after the last task (the two truncated runs excepted, now replaced). For the reruns, the time-span check in `measurement_sanity.py` shows that Wattmeter, RAPL and provenance spans agree. The recording starts together with the Nextflow launch, so the energy over the full file includes Nextflow startup and shutdown.
