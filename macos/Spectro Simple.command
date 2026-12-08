#!/bin/bash
# Double-click on a Mac to start Spectro Simple.
# The first run sets up a private Python environment in .venv (needs internet, ~2 minutes).
cd "$(dirname "$0")" || exit 1

pause() { echo; read -r -p "Press Return to close this window." _; }

if [ ! -x .venv/bin/python ]; then
    # Prefer a real Python 3.10+ (python.org or Homebrew) over Apple's /usr/bin/python3,
    # which on a fresh Mac only offers to install the developer tools (and Python 3.9).
    # (Merely running that placeholder pops up an install dialog, so it is skipped.)
    PY=""
    for p in "$SPECTRO_PYTHON" /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
             /opt/homebrew/bin/python3 /usr/local/bin/python3 "$(command -v python3)"; do
        [ -n "$p" ] && [ "$p" != /usr/bin/python3 ] || continue
        if [ -x "$p" ] &&
           "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
            PY="$p"; break
        fi
    done
    if [ -z "$PY" ]; then
        echo "Python 3.10 or newer is needed."
        echo "Download the macOS installer from https://www.python.org/downloads/ ,"
        echo "install it, then double-click this file again."
        pause; exit 1
    fi
    echo "First run: setting up with $("$PY" --version) (this takes a couple of minutes)…"
    "$PY" -m venv .venv || { echo "Could not create the Python environment."; pause; exit 1; }
    .venv/bin/pip install --upgrade pip
    if ! .venv/bin/pip install -r requirements.txt; then
        echo "Install failed. Check the internet connection, then try again."
        rm -rf .venv
        pause; exit 1
    fi
fi

.venv/bin/python spectro_simple.py || pause
