#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
echo "Starting AI Lab 3: Adversarial Emergency Routing Simulation..."
# Homebrew / system Pythons refuse system-wide pip installs (PEP 668: "externally-managed-environment"),
# so the packages go into a virtual environment inside the project (.venv, created on the first run).
if [ ! -x .venv/bin/python3 ]; then
  echo "Creating a virtual environment in .venv (first run only)..."
  python3 -m venv .venv
fi
PY=.venv/bin/python3
"$PY" -m pip install -r requirements.txt --quiet --disable-pip-version-check
"$PY" scripts/lab3_experiments.py "$@"
# Then the live version: the web app, "♟️ Adversarial (Lab 3)" mode (skip it with --no-gui)
case " $* " in
  *" --no-gui "*) ;;
  *) echo "Opening the web app: click '♟️ Adversarial (Lab 3)', then Start and Destination on the map."
     "$PY" run.py ;;
esac
