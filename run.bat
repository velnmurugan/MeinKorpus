@echo off
rem ============================================================================
rem  MeinKorpus launcher for Windows.
rem  First run: creates a Python venv, installs the Python packages, and installs
rem  Ollama (local AI runtime) if it is missing. Internet is needed only for these
rem  one-time installs and for downloading AI models from inside the app.
rem  The app itself never connects to the internet.
rem ============================================================================
setlocal
cd /d "%~dp0"

where python >nul 2>nul || (
    echo Python 3.10+ is required. Install it from https://www.python.org/downloads/ and tick "Add python to PATH".
    pause & exit /b 1
)

if not exist .venv (
    echo [1/3] Creating Python environment...
    python -m venv .venv || (echo Could not create venv & pause & exit /b 1)
    .venv\Scripts\python -m pip install --upgrade pip >nul
)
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
