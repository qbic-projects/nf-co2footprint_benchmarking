# Benchmarking-Experiments

## Schema
![Benchmarking schema](assets/Benchmarking-schema.png)

## Preparation
- Only the benchmarking user should be present on the platform
- The workstation must be emptied of other processes
- The fan speed should be set to 100% to avoid variations in cooling power
- `kernel.perf_event_paranoid=-1` needs to be set during benchmarking for `perf stat -e power/energy-pkg/` to work

## Config
```config
plugins {
  id 'nf-co2footprint@1.1.0'
}

co2footprint {

    // File parameters
    String co2_timestamp = new java.util.Date().format( 'yyyy-MM-dd_HH-mm-ss')
    traceFile = "${params.outdir}/pipeline_info/co2footprint_trace_${co2_timestamp}.txt"
    summaryFile = "${params.outdir}/pipeline_info/co2footprint_summary_${co2_timestamp}.txt"
    reportFile = "${params.outdir}/pipeline_info/co2footprint_report_${co2_timestamp}.html"

    // Carbon parameters
    location = 'DE'
    pue = 1.0
}

trace {
    raw = true
    fields = [
      'task_id', 'hash', 'native_id', 'name', 'status', 'exit', 'submit', 'duration', 'realtime', '%cpu', 'peak_rss', 'peak_vmem', 'rchar', 'wchar', // Standard
      'start', 'complete', 'cpus', 'memory', 'process', // For Ichnos
      'disk', 'read_bytes', 'write_bytes' // Interest
    ]
}
```

## Measuring
- plugin
- wallplug

## Runs

### Idle
- 1 user logged into workstation running `perf stat -e power/energy-pkg/ sleep 1h` 
    - 3 * 1h

### Blank runs
- Delete the complete run directory after each run
- Repeat 5 times:
    - demo (1min)
    - ampliseq (15min)
    - airrflow (30min)
    - MHCquant (1h)

### Impact of plugin
Run the "Blank run" without the plugin.

### Effect of hyper-threading
- Configurations
    - 2 cores - 2 threads
    - 2 cores - 3 threads
    - 2 cores - 4 threads
    - 1 core - 2 threads
    - 1 core - 1 thread
- Pipelines:
    - Ampliseq
    - MHCquant

### Intel & AMD processors
Run Blank runs on "Firefly" and compare to "Ramses" blank runs

