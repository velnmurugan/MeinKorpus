#!/usr/bin/env bash
# MeinKorpus launcher (Linux/macOS). First run installs Python packages and, optionally, Ollama.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && .venv/bin/pip install -e . || exit 1
fi
if ! command -v ollama >/dev/null 2>&1; then
  echo "Ollama (local AI runtime) not found. Install it? [y/N]"
  read -r ans
  if [ "$ans" = "y" ]; then
    if [ "$(uname)" = "Darwin" ]; then brew install ollama || true; else curl -fsSL https://ollama.com/install.sh | sh; fi
  fi
fi
if command -v ollama >/dev/null 2>&1; then
  curl -s -o /dev/null http://127.0.0.1:11434/api/tags 2>/dev/null || (nohup ollama serve >/dev/null 2>&1 &)
fi
exec .venv/bin/python -m meinkorpus
