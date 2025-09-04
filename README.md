# Evaluation of energy measurements on Thanos during different pipeline runs

## Usage:
```bash
git clone https://github.com/qbic-projects/EnergyMeasurements.git
cd EnergyMeasurements
uv sync
```
You can then run the scripts in evaluation and summary:

### summary.ipynb
- Aim to make a summary table with
    - average pipeline energy 
    - average total computer energy
    - time frame (start, end, duration)

### plotting.ipynb
- Visulatize difference between plugin and wall-plug measurements

## Server info
- Info about Thanos is contained in its directory under measurements