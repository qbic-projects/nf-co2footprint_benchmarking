# Evaluation of Energy Measurements on Thanos During Nextflow Pipeline Runs

This repository contains tools and notebooks to **record, summarize and evaluate
energy consumption and CO₂ emissions** for Nextflow pipelines executed on the
QBiC Thanos HPC cluster (and other servers).

---

## 🛠 Installation

Clone the repository and install the dependencies:

```bash
git clone https://github.com/qbic-projects/EnergyMeasurements.git
cd EnergyMeasurements
uv sync
```

---

## 📂 Data Organisation

All measurement results are stored in the `measurements/` directory with the
structure:

```text
measurements/
└── <server_name>/           # e.g. thanos
    └── <pipeline_name>/     # e.g. demo
        ├── ichnos_baseline/
        │   ├── ichnos_<timestamp>-summary.txt
        │   ├── ichnos_<timestamp>-trace.csv
        ├── ichnos_linear/
        ├── ichnos_minmax/
        ├── <pipeline_name>_<timestamp>.tsv        # Wattmeter measurements
        ├── execution_trace_<timestamp>.txt         # Raw Nextflow execution trace
        ├── co2footprint_trace_<timestamp>.tsv     # nf-co2footprint plugin output
```

**Key points**

- **Server-specific folders** – one folder per machine (e.g. `measurements/thanos`).
- **Pipeline-specific folders** – one folder per pipeline/run (e.g. `measurements/thanos/demo`).
- **Timestamped files** – all files include a timestamp  
  `%Y-%m-%d_%H-%M-%S` to associate them with a single pipeline run.

---

## 🌱 Ichnos Output

Running the second section in `scripts/benchmarking.ipynb` produces
Ichnos output inside the corresponding pipeline folder:

- **Summary files** – `ichnos_<timestamp>-summary.txt`
- **Trace files** – `ichnos_<timestamp>-trace.csv`

Each file is grouped by the processor power model used:

- `ichnos_baseline/`
- `ichnos_linear/`
- `ichnos_minmax/`

---

## 📒 Scipts

| Script   | Purpose |
|----------|---------|
| `measure/measuring.py` | Measurning runs on a remote machine with the WattMeter. |
| `measure/Recorder.py` | Recorder interaction with the WattMeter. |
| `calculate/ichnos.py` | Calculate emissions using Ichnos based on Nextflow execution traces. |
| `summarize/summaries.py` | Generate combined `.tsv` summaries of Ichnos, nf-co2footprint and Wattmeter results. |
| `evaluate/summary_stats.ipynb` | Summarize some stats. |

---

## ✅ Summary

- Central folder: **`out/measurements/`**  
- Hierarchy: **server → pipeline → run**  
- Data: raw Nextflow traces, nf-co2footprint results, wattmeter measurements, and Ichnos outputs.

Use the provided `scripts/benchmarking.ipynb` notebook to:
1. Run a pipeline remotely and measure the electricity with a wattmeter
2. Compute emissions (Ichnos)
3. Combine and summarise measurements

Then use `scripts/visualize_results.ipynb` to:
4. Create plots and evaluate energy and CO₂ footprints.
