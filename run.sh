#!/usr/bin/env bash
# One-click start on Linux/macOS. Creates a venv on first run.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && .venv/bin/pip install -e . || exit 1
fi
exec .venv/bin/python -m paperdesk
