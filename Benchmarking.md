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
  id 'nf-co2footprint@1.4.0'
}

co2footprint {
    // File parameters
    trace {
        file = "${params.outdir}/pipeline_info/co2footprint_trace_${params.trace_report_suffix}.txt"
    }
    report {
        file = "${params.outdir}/pipeline_info/co2footprint_report_${params.trace_report_suffix}.html"
    }
    provenance {
        file = "${params.outdir}/pipeline_info/co2footprint_data_${params.trace_report_suffix}.yaml"
        emissionMetricsOnly = false
    }

    // Carbon parameters
    location = 'DE'
    pue = 1.0
    // emApiKey = YOUR KEY
}

timeline {
    enabled = true
    file    = "${params.outdir}/pipeline_info/execution_timeline_${params.trace_report_suffix}.html"
}
report {
    enabled = true
    file    = "${params.outdir}/pipeline_info/execution_report_${params.trace_report_suffix}.html"
}
dag {
    enabled = true
    file    = "${params.outdir}/pipeline_info/pipeline_dag_${params.trace_report_suffix}.html"
}

trace {
    enabled = true
    file    = "${params.outdir}/pipeline_info/execution_trace_${params.trace_report_suffix}.txt"
    raw = true
    sep = ','
    fields = [
      'task_id', 'hash', 'native_id', 'name', 'status', 'exit', 'submit', 'duration', 'realtime', '%cpu', 'peak_rss', 'peak_vmem', 'rchar', 'wchar', // Standard
      'start', 'complete', 'cpus', 'memory', 'process', 'hostname', // For Ichnos
      'cpu_model', // Post run calculations
      'disk', 'read_bytes', 'write_bytes', // Interest
    ]
}
```

## Measuring
- plugin
- wallplug

### Idle
- 1 user logged into workstation running `perf stat -e power/energy-pkg/ sleep 1h` 
    - 3 * 1h


