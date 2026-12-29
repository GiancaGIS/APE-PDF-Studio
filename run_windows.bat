@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv-build\Scripts\python.exe" (
    echo [APE PDF Studio] Prima installazione. Creo ambiente Python...
    where py >nul 2>&1
    if errorlevel 1 (
        python -m venv .venv-build
    ) else (
        py -3.14 -m venv .venv-build
    )
    if errorlevel 1 goto :error
)

".venv-build\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 14))"
if errorlevel 1 (
    echo Ricrea .venv-build con la versione di Python 3.14 x64 indicata in requirements-release.txt.
    pause
    exit /b 1
)

".venv-build\Scripts\python.exe" -c "import PySide6, pypdf, pdf2docx, docx, cryptography, ape_pdf_studio, pymupdf; from packaging.version import Version; from ape_pdf_studio.core.security.policy import configure_parser; configure_parser(); assert Version(PySide6.__version__) >= Version('6.12.1'); assert Version(pypdf.__version__) >= Version('7.4.2'); assert Version(pymupdf.mupdf_version) >= Version('1.28.7')" >nul 2>&1
if errorlevel 1 (
    echo [APE PDF Studio] Installo dipendenze...
    powershell -NoProfile -ExecutionPolicy Bypass -File build_tools\windows\build_patched_mupdf.ps1 -PythonExe .venv-build\Scripts\python.exe
    if errorlevel 1 goto :error
    ".venv-build\Scripts\python.exe" -m pip install --find-links .dev-deps\patched-wheels -r requirements-release.txt -e .
    if errorlevel 1 goto :error
)

set "APE_DEV_SANDBOX=1"
powershell -NoProfile -ExecutionPolicy Bypass -File build_tools\windows\build_windows_sandbox.ps1 -Development
if errorlevel 1 goto :sandbox_error
if not exist ".dev-deps\sandbox-python-3.14.11\python.exe" (
    ".venv-build\Scripts\python.exe" build_tools\windows\prepare_sandbox_runtime.py
    if errorlevel 1 goto :sandbox_error
)
".venv-build\Scripts\python.exe" -m ape_pdf_studio %*
if errorlevel 1 goto :error
exit /b 0

:sandbox_error
echo.
echo Preparazione della sandbox Windows non riuscita. Controlla il messaggio precedente.
pause
exit /b 1

:error
echo.
echo Impossibile avviare il programma. Verifica Python e connessione Internet.
pause
exit /b 1
