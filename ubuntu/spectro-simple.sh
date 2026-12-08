#!/bin/bash
# Start the app from a terminal. Runs ./setup.sh first if it hasn't been run yet.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
[ -x .venv/bin/python ] || ./setup.sh || exit 1
exec .venv/bin/python spectro_simple.py "$@"
