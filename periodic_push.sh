#!/bin/bash
# Make git commits for this repo in a periodic manner

# Repeat a number of times specified in the first argument
count=$1
for i in $(seq $count); do
  git add -A    # Stage
  git commit -a -m "Update benchmarking results $i" # Commit
  git pull  # Pull changes
  git push  # Push changes
  sleep $2  # Wait for a specified period
done
