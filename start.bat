@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv || py -3 -m venv .venv || goto error
)
".venv\Scripts\python.exe" -c "import fastapi,uvicorn,openpyxl,python_multipart,defusedxml,tzdata" >nul 2>nul
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto error
)
".venv\Scripts\python.exe" start.py %*
if errorlevel 1 goto error
exit /b 0
:error
echo Startup failed. Please check Python 3.11+ and README.md.
pause
exit /b 1
