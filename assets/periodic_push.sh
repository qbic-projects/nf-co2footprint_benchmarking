#!/bin/bash

# Source - https://stackoverflow.com/a/3737773
# Posted by Joe Koberg, modified by community. See post 'Timeline' for change history
# Retrieved 2026-06-03, License - CC BY-SA 4.0

for run in {1..100}; do
  git add .
  git commit -a -m "Update benchmarking results $run"
  git push
  sleep 1h
done
