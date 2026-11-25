# Archive

Kept outside `out/measurements/` so that summaries and analyses skip it. Temporary: delete together with the old data.

| Folder | Content |
|---|---|
| `failed/ramses/4.6/` | `parallel-3`, `parallel-4`: erroneous instances (29 Aug 2026) |
| `failed/ramses/4.9/rnaseq-memory-optimized-parallel-3/` | Incomplete attempt: failed `STAR_ALIGN_IGENOMES` tasks, fewer execution traces than Wattmeter files |
| `failed/ramses/4.9/detaxizer-memory-optimized/` | Leftover idle files and one Wattmeter summary of an earlier attempt, no traces or plugin output |
| `failed/firefly/4.9/taxprofiler/` | Four failed runs, repeated successfully afterwards: 2026-11-04_15-29-53 and 2026-11-05_14-30-24 (failed); 2026-11-06_10-09-29 and 15-20-57 (no RAPL values; rerun 2026-11-11) |
| `failed/ramses/4.9/taxprofiler-memory-optimized-parallel-2/` | Two instances of one run (2026-10-28_06-01-40/41): the Wattmeter stops about 31-33 min early; rerun 2026-11-18 |
| `failed/ramses/4.9/standard-rnaseq/` | `rnaseq` run 2026-10-15_10-02-59: about 10% higher power and energy than the other repetitions, cause unknown; repeated 2026-11-17 |
| `failed/ramses/4.9/without-plugin/` | `taxprofiler` and `detaxizer`, 3 runs each (2026-11-19): no RAPL values (`perf stat` counters `<not supported>`, cause unknown). Rerun 2026-11-23 |
| `old/idle/` | Replaced idle measurements (Ramses 5 June 2026, Firefly 10 July 2026); `4.9` has its own |
| `old/OLD_DATA_NOTES.md` | Notes on versions before `4.9` |
