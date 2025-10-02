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
        ├── nextflow_trace_<timestamp>.txt         # Raw Nextflow execution trace
        ├── co2footprint_trace_<timestamp>.tsv     # nf-co2footprint plugin output
```

**Key points**

- **Server-specific folders** – one folder per machine (e.g. `measurements/thanos`).
- **Pipeline-specific folders** – one folder per pipeline/run (e.g. `measurements/thanos/demo`).
- **Timestamped files** – all files include a timestamp  
  `%Y-%m-%d_%H-%M-%S` to associate them with a single pipeline run.

---

## 🌱 Ichnos Output

Running the notebook `calculation/ichnos_emissions.ipynb` produces
Ichnos output inside the corresponding pipeline folder:

- **Summary files** – `ichnos_<timestamp>-summary.txt`
- **Trace files** – `ichnos_<timestamp>-trace.csv`

Each file is grouped by the processor power model used:

- `ichnos_baseline/`
- `ichnos_linear/`
- `ichnos_minmax/`

---

## 📒 Notebooks

| Notebook | Purpose |
|----------|---------|
| `calculation/ichnos_emissions.ipynb` | Calculate emissions using Ichnos based on Nextflow execution traces. |
| `summary/build_summaries.ipynb` | Generate combined `.tsv` summaries of Ichnos, nf-co2footprint and Wattmeter results. |
| `evaluation/visualize_results.ipynb` | Create figures and analyses from the summary files. |

---

## ✅ Summary

- Central folder: **`measurements/`**  
- Hierarchy: **server → pipeline → run**  
- Data: raw Nextflow traces, nf-co2footprint results, wattmeter measurements, and Ichnos outputs.

Use the provided notebooks to:
1. Compute emissions (Ichnos)
2. Combine and summarise measurements
3. Create plots and evaluate energy and CO₂ footprints.
