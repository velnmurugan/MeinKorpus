@echo off
rem One-click start on Windows. Creates a venv on first run.
cd /d "%~dp0"
if not exist .venv (
    python -m venv .venv || (echo Python 3.10+ is required & pause & exit /b 1)
    .venv\Scripts\pip install -e . || (pause & exit /b 1)
)
.venv\Scripts\pythonw -m paperdesk
