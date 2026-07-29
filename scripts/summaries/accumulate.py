#! /env/bin/python

from genericpath import isfile
import os
import sys
import argparse

import pandas as pd

# Ensure project root is on sys.path for package-relative imports
# (when run as a script, sys.path[0] is the script's directory, not the project root)
_scripts_root = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _scripts_root not in sys.path:
    sys.path.insert(0, _scripts_root)

from scripts.logging.logging import logger


def read_table(path: str, ignore_no_file: bool = False) -> pd.DataFrame:
    if os.path.isfile(path):
        return pd.read_csv(path, sep="\t")
    else:
        if not ignore_no_file:
            raise FileNotFoundError(path)
        return pd.DataFrame()


def sum_col(df: pd.DataFrame, col: str):
    if df.empty:
        return 0.0
    energy_consumption = df[col]
    if energy_consumption.empty:
        return 0.0
    else:
        return float(energy_consumption.sum())


def sum_energy_consumption(path: str, ignore_no_file: bool = False):
    df = read_table(path, ignore_no_file)
    return sum_col(df, "energy_consumption[Wh]")


def sum_carbon_emissions(path: str, ignore_no_file: bool = False):
    df = read_table(path, ignore_no_file)
    return sum_col(df, "CO2e[g]")


def accumulate_emissions(base_path: str, out_path: str = "summed_emissions.txt"):
    summed_emissions = {
        "Plugin energy_consumption[Wh]": 0.0,
        "Plugin CO2e[g]": 0.0,
        "Wattmeter energy_consumption[Wh]": 0.0,
        "RAPL energy_consumption[Wh]": 0.0,
    }

    for root, dirs, files in os.walk(base_path):
        if os.path.basename(root) == "summaries":
            if "summary_plugin_post_run_runs.tsv" in files:
                plugin_summary = os.path.join(root, "summary_plugin_post_run_runs.tsv")
            else:
                plugin_summary = os.path.join(root, "summary_plugin_runs.tsv")

            if "summary_measurement_runs.tsv" in files:
                wattmeter_summary = os.path.join(root, "summary_measurement_runs.tsv")
            else:
                wattmeter_summary = os.path.join(root, "summary_wattmeter_runs.tsv")

            if "summary_perf_runs.tsv" in files:
                rapl_summary = os.path.join(root, "summary_perf_runs.tsv")
            else:
                rapl_summary = os.path.join(root, "summary_rapl_runs.tsv")

            summed_emissions["Plugin energy_consumption[Wh]"] += sum_energy_consumption(
                plugin_summary, True
            )
            summed_emissions["Plugin CO2e[g]"] += sum_carbon_emissions(
                plugin_summary, True
            )
            summed_emissions["Wattmeter energy_consumption[Wh]"] += (
                sum_energy_consumption(wattmeter_summary, True)
            )
            summed_emissions["RAPL energy_consumption[Wh]"] += sum_energy_consumption(
                rapl_summary, True
            )

    summary = "\n".join([f"{key}: {value}" for key, value in summed_emissions.items()])

    if out_path:
        with open(out_path, "w") as out_file:
            out_file.write(summary)

    print(summary)

    return summary


# --- CLI --------------------------------------------------------------------
argparser = argparse.ArgumentParser("Benchmarking summarizer")
argparser.add_argument("-d", "--dir")
argparser.add_argument("-o", "--out")

if __name__ == "__main__":
    args = argparser.parse_args()

    accumulate_emissions(args.dir, args.out)
