# Evaluation of energy measurements on Thanos during different pipeline runs

## TODO:
- [x] Calculate average energy during idle
- [ ] Compare predictions with plugin with energy expended during run
- [ ] Make plots to showcase this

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
