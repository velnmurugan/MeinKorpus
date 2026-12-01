@echo off
rem ============================================================================
rem  MeinKorpus launcher for Windows.
rem  First run: installs Python if it is missing, creates a Python venv, installs the
rem  Python packages, and installs Ollama (local AI runtime) if it is missing. Internet is needed only for these
rem  one-time installs and for downloading AI models from inside the app.
rem  The app itself never connects to the internet.
rem ============================================================================
setlocal
cd /d "%~dp0"

rem ---- Python 3.10+: use what is installed, otherwise install it (winget), no manual step needed
set "PY="
set "PYCHK=import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
python -c "%PYCHK%" >nul 2>nul && set "PY=python"
if not defined PY py -3 -c "%PYCHK%" >nul 2>nul && set "PY=py -3"
if not defined PY call :find_python
if defined PY goto have_python

echo [0/3] Python was not found. Installing Python 3.12 for this user (one time, needs internet)...
where winget >nul 2>nul || goto no_winget
winget install --id Python.Python.3.12 -e --scope user --silent --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto have_python
echo Python was installed but could not be found yet. Close this window and start run.bat again.
pause & exit /b 1

:no_winget
echo Python 3.10 or newer is required and could not be installed automatically (winget is missing).
echo Install it from https://www.python.org/downloads/ (tick "Add python to PATH"), then start run.bat again.
pause & exit /b 1

:find_python
for %%V in (313 312 311 310) do (
    if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe""
    if not defined PY if exist "%ProgramFiles%\Python%%V\python.exe" set "PY="%ProgramFiles%\Python%%V\python.exe""
)
exit /b 0

:have_python
if exist .venv\Scripts\python.exe goto have_venv
echo [1/3] Creating Python environment...
%PY% -m venv .venv || (echo Could not create the Python environment & pause & exit /b 1)
.venv\Scripts\python -m pip install --upgrade pip >nul
:have_venv
echo [2/3] Checking Python packages (PySide6, pypdf, openpyxl, numpy)...
.venv\Scripts\pip install -q -e . || (echo pip install failed & pause & exit /b 1)

rem ---- Ollama (local AI). Optional: the app runs without it; AI features stay off.
set OLLAMA_EXE=
where ollama >nul 2>nul && set OLLAMA_EXE=ollama
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe
if "%OLLAMA_EXE%"=="" (
    echo [3/3] Ollama not found. Installing local AI runtime via winget ^(you can press Ctrl+C to skip^)...
    where winget >nul 2>nul && (
        winget install --id Ollama.Ollama -e --accept-package-agreements --accept-source-agreements
    ) || (
        echo winget is not available. Install Ollama manually from https://ollama.com/download
    )
)

rem ---- Tesseract OCR (optional, for scanned PDFs). Silent install via winget; skip if present.
set TESS=
where tesseract >nul 2>nul && set TESS=1
if exist "%ProgramFiles%\Tesseract-OCR\tesseract.exe" set TESS=1
if "%TESS%"=="" (
    where winget >nul 2>nul && (
        echo [3/3] Installing Tesseract OCR for scanned PDFs ^(optional, Ctrl+C to skip^)...
        winget install --id UB-Mannheim.TesseractOCR -e --silent --accept-package-agreements --accept-source-agreements
    )
)

rem ---- make sure Ollama is serving (it usually auto-starts on Windows)
if not "%OLLAMA_EXE%"=="" (
    curl -s -o nul http://127.0.0.1:11434/api/tags 2>nul || start "" /b "%OLLAMA_EXE%" serve
)

rem ---- launch; if it dies at once, show the error instead of nothing
.venv\Scripts\python -c "import meinkorpus.app" || (echo MeinKorpus failed to import. Run run_debug.bat to see the error. & pause & exit /b 1)
start "" .venv\Scripts\pythonw -m meinkorpus
endlocal
