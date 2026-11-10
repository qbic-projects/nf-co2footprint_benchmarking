# Notes on data before 4.9

Moved out of the README and `out/measurements/KNOWN_ISSUES.md`. Delete together with the old data.

## Idle measurements

`4.3`, `4.4` and `4.6` reuse the idle measurements from 5 June 2026 (now in `out/archive/old/idle/ramses/`); `4.9` has its own.

## Failed runs

(now `out/archive/failed/ramses/4.6/`)
Erroneous instances of the `4.6` parallel runs (29 Aug 2026), moved out of `out/measurements/ramses/4.6/` on 1 Sep 2026.

## Known gap in `4.6`

One `parallel-4` replicate
(`execution_trace_2026-09-03_01-03-12.txt`, in
`out/measurements/ramses/4.6/parallel-4/pipelines/taxprofiler/`) has no
matching `co2footprint_data_2026-09-03_01-03-12.{yaml,json}` — that run's
live plugin provenance write never completed, so `summary_session_runs.tsv`
for that run has one fewer row than the other summary files. Unrelated: a
different `parallel-4` replicate had one task OOM-killed and automatically
retried by Nextflow (`status=FAILED`, exit 137); the retry completed
normally, but the failed attempt's wasted runtime/CPU/memory is excluded
from `summary_execution_trace_runs.tsv` (see `summarize_execution_trace` /
`load_raw_execution_traces`, which both drop `FAILED` rows).

## Wattmeter gaps in old failed files

Four files in `out/archive/failed/ramses/4.6` (parallel-3 and parallel-4, taxprofiler, 2026-08-29) have gaps of about 30 s. Their position in the run was not checked.
