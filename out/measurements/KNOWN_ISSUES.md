# Known issues in the 4.9 measurements

Checked on 2026-11-09 for internal consistency (traces, wattmeter, RAPL, idle). The values themselves were not checked against the experimental design. Times are from the files; causes marked "unknown" or "probable" are not confirmed.

## Do not use for energy

- **Truncated wattmeter, Ramses `taxprofiler-memory-optimized-parallel-2`, runs 2026-10-28_06-01-40 and 2026-10-28_06-01-41.** The wattmeter stops about 31-33 min before the pipeline ends (1.77 h recorded vs 2.30 h pipeline), mid-run at about 246 W. Cause unknown. Energy values for these two runs are too low (about 1262 kJ instead of about 1700 kJ).

## Use with care

- **Wattmeter gap at the start, Firefly 4.9 (10 of 12 runs).** One gap of 10-50 s at the very start of the file, before the first task. Affected: detaxizer 2026-11-05_16-11-22 (50 s), 17-54-53 (14 s), 19-39-24, 21-24-25, 23-09-39 and 2026-11-06_00-53-33 (15 s each); taxprofiler 2026-11-04_17-39-59 (15 s), 2026-11-04_22-50-20 (10 s), 2026-11-05_04-04-50 (11 s), 2026-11-05_09-16-57 (10 s). Not affected: taxprofiler 2026-11-06_10-09-29 and 15-20-57. Probable cause: `Recorder.py` skips readings that raise `TimeoutError`, likely while the Bluetooth link settles. The summarizer sums samples assuming 0.5 s spacing, so the missing seconds count as zero energy (under 0.5% of a run).
- **No RAPL values, Firefly taxprofiler 2026-11-06_10-09-29 and 2026-11-06_15-20-57.** The `perf stat` counters are `<not supported>` (counter names end in `/u`, user mode only), so the RAPL columns in `summary_rapl_runs.tsv` are NaN. Cause unknown, probably `perf_event_paranoid` was not `-1` for these runs. The wattmeter data of these runs is intact.
- **Higher power in one Ramses rnaseq run, standard, 2026-10-15_10-02-59.** Median power 156 W vs 140 W in the other two runs, RAPL package energy +11%, for the same CPU-hours. Cause unknown. No idle measurement exists from that period.
- **`realtime = 0` in execution traces.** 5-21 tasks per run have `realtime = 0` although `duration` is 350-1330 ms and `%cpu` is sometimes 500-800%. Probably a failed read of the task trace, not a true value. Affects every run, so the "Fixed 0ms trace" commit is only partly effective.
- **Shared meter in parallel runs.** The wattmeter files of parallel runs (`*-parallel-2/3/4`) record the whole machine, so the runs of one group see the same power draw. Per-run energy must be split between them.
- **Identical Ramses idle files.** All Ramses experiment folders contain byte-identical copies of the three idle measurements from 2026-10-29. They are not independent per experiment.
- **Fewer repetitions.** Ramses rnaseq memory-optimized has 1 run (2 in parallel-2), standard has 3.

## Notes, no action needed

- **Timestamp without fractional seconds.** `ramses/4.9/taxprofiler-memory-optimized-parallel-4/pipelines/taxprofiler/wattmeter_2026-10-17_00-33-24.tsv` has one row (`2026-10-17T03:23:01+00:00`) without fractional seconds. The data is fine and the repo code reads the file correctly (`summarize.py` converts only the first and last timestamp; `measurement_sanity.py` uses `format="ISO8601"`). Only a plain `pd.to_datetime` on the whole timestamp column fails; use `format="ISO8601"`. The file was left unchanged.
- **Wattmeter coverage.** In all 63 runs the wattmeter starts 31-303 s before the first task and, except for the two truncated runs, ends 4-23 s after the last task. The recording starts together with the Nextflow launch, so the energy over the full file includes Nextflow startup and shutdown.
