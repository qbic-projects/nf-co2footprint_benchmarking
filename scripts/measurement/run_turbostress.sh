#!/usr/bin/env bash
#
# `run_turbostress.sh <run-label> <machine/run-name>`
#
# Runs the turbostress Docker container 3 times (with a 10 min pause
# between runs), filtering the output down to:
#   1. CSV header
#   2. all CPUStress rows (every load level)
#   3. any row where load == 100
#
# Results are written to `results/<run-label>/ts-<machine/run-name>-<N>.csv`
# All previous results in `results/<run-label>` will be deleted.

# Strip docker noise, then keep only:
#   - header row
#   - all CPUStress rows (every load level)
#   - rows with load = 100 (any test)
FILTER="sed -n '/^stress-ng/!{/^[a-zA-Z]/p}' | awk -F',' 'NR==1 || \$1==\"CPUStress\" || \$3==100'"

rm -rf "results/$1"
mkdir -p "results/$1"
for i in {1..3}; do
	echo "Starting turbostress run $i"
        docker run -it --privileged turbostress --cpu-info=False --load-step=10 --ipsec=false 2>&1 \
                | eval "$FILTER" > "results/$1/ts-$2-$i.csv"
	echo "Completed run $i"
        sleep 10m
done