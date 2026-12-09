# 4.9 runs: settings per experiment

Generated on 2026-11-10, updated on 2026-11-25 for the reruns and the `without-plugin` runs (rnaseq standard, taxprofiler parallel-2 on Ramses; taxprofiler on Firefly; see `KNOWN_ISSUES.md`), from the files in `out/measurements/*/4.9/` (run counts, dates, plugin version, post-runs, idle) and from `assets/4.9.yaml` / `assets/4.9-firefly.yaml` (settings). A run is one `execution_trace_*.txt`; in `parallel-N`, N runs share one start time and one wattmeter.

| Machine | Experiment | Pipeline | Runs | Dates (2026) | Parallel | Memory-optimized | Plugin (live) | Idle set |
|---|---|---|---|---|---|---|---|---|
| Ramses | standard | taxprofiler | 6 | 14 Oct | 1 | no | 1.4.1 | 29 Oct |
| Ramses | standard | detaxizer | 6 | 16–26 Oct | 1 | no | 1.4.1 | 29 Oct |
| Ramses | standard | rnaseq | 3 | 26–27 Oct, 17 Nov | 1 | no | 1.4.1 | 29 Oct |
| Ramses | taxprofiler-memory-optimized | taxprofiler | 3 | 16–28 Oct | 1 | yes | 1.4.1 | 29 Oct |
| Ramses | taxprofiler-memory-optimized-parallel-2 | taxprofiler | 6 (3 batches) | 16 Oct, 28 Oct, 18 Nov | 2 | yes | 1.4.1 | 29 Oct |
| Ramses | taxprofiler-memory-optimized-parallel-3 | taxprofiler | 9 (3 batches) | 16–28 Oct | 3 | yes | 1.4.1 | 29 Oct |
| Ramses | taxprofiler-memory-optimized-parallel-4 | taxprofiler | 12 (3 batches) | 17–29 Oct | 4 | yes | 1.4.1 | 29 Oct |
| Ramses | detaxizer-memory-optimized | detaxizer | 3 | 2 Nov | 1 | yes | 1.4.1 | 29 Oct |
| Ramses | rnaseq-memory-optimized | rnaseq | 1 | 17 Oct | 1 | yes | 1.4.1 | 29 Oct |
| Ramses | rnaseq-memory-optimized-parallel-2 | rnaseq | 2 (1 batch) | 17 Oct | 2 | yes | 1.4.1 | 29 Oct |
| Ramses | without-plugin | taxprofiler | 3 | 23 Nov | 1 | no | none | 29 Oct |
| Ramses | without-plugin | detaxizer | 3 | 23 Nov | 1 | no | none | 29 Oct |
| Ramses | without-plugin | rnaseq | 1 | 24-25 Nov | 1 | no | none | 29 Oct |
| Firefly | standard | taxprofiler | 6 | 4–5 Nov, 11 Nov | 1 | no | 1.4.1 | 4 Nov |
| Firefly | standard | detaxizer | 6 | 5–6 Nov | 1 | no | 1.4.1 | 4 Nov |

## Common to all rows

- Pipelines: taxprofiler 2.0.1, detaxizer 1.3.0, rnaseq 3.23.0; profile `test_full`, apptainer.
- Nextflow 26.10.0 (`NXF_VER` in the yaml); detaxizer additionally with `NXF_SYNTAX_PARSER=v1`.
- Parameters: one `params.json` per pipeline folder, copied from one run (named by its `trace_report_suffix`). The files are identical across experiments of the same pipeline, apart from the home-directory paths in detaxizer's `genomes` block. Memory-optimized and parallel settings are Nextflow config, not parameters, so they do not appear there.
- Test data: the Ramses standard detaxizer run of 2026-10-16 used `nf-core/test-datasets` commit `35c56df`, all later detaxizer runs `9ee5a02` (`data_provenance/test-datasets_versions.tsv`). The only change between them is an added `samplesheet_bbmap_blastn.csv`; `test_full` reads `samplesheet.full.csv`, so all runs used the same input.
- Idle: 3 × 10 min (`perf stat … sleep 10m` + wattmeter), subtracted from the wattmeter and RAPL values. Ramses idle files are identical copies in every experiment folder.
- `post_run/` and `post_run_linear_fit/`: all 63 runs, redone with plugin 1.4.1 on Nextflow 26.04.9 (see README). Checked on 2026-11-19: every `post_run_*.config` and output JSON names 1.4.1, the same as the live runs (`check_post_run_plugin` in `measurement_sanity.py`).
- `without-plugin`: Ramses only, run with `use_plugin: False` to measure the plugin overhead. No plugin output, so no `post_run/` folders; Wattmeter, RAPL, trace and Ichnos+ only. Compared with `standard`.
- Memory-optimized: per-process memory set to the HTML report's recommendation (whole GB) and executor limited to 64 CPUs / 125 GB; exact values in `config_additions` of `assets/4.9.yaml`.
- Machine constants (CPU, power models): `out/measurements/<machine>/machine_config.json`.
