#!/bin/bash
# TODO: add proper way to integrate script
# Measures the Watts via turbostat ever 0.5s during a command execution
# Usage: measure_PkgWatt -o <outfile> <COMMAND>

OUTFILE="turbostat_log.csv"

# --- Parse options ---
while [[ "$1" == -* ]]; do
    case "$1" in
        -o|--output)
            OUTFILE="$2"
            shift 2
            ;;
	*)
            echo "Unknown option: $1"
            exit 1
            ;;
    esac
done

# Remaining arguments = the command to run
if [ $# -eq 0 ]; then
    echo "Usage: $0 [-o outfile] <command> [args...]"
    exit 1
fi

CMD=("$@")

# --- Begin logging ---
echo "PkgWatt" > "$OUTFILE"

turbostat --interval 0.5 --quiet --no-msr --show PkgWatt | stdbuf -oL awk '/^[0-9]/ { print $0; }' >> "$OUTFILE" & ts_pid=$!

# --- Run the command ---
"${CMD[@]}"

# --- Stop turbostat ---
kill "$ts_pid" 2>/dev/null
wait "$ts_pid" 2>/dev/null

exit 0