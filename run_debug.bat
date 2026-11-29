@echo off
rem Runs MeinKorpus with a console window so errors are visible.
cd /d "%~dp0"
if not exist .venv (echo Run run.bat first. & pause & exit /b 1)
.venv\Scripts\pip install -q -e .
.venv\Scripts\python -m meinkorpus
pause
