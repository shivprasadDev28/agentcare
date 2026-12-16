@echo off
cd /d "%~dp0.."
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
set HOST=127.0.0.1
set PORT=8000
if exist .env (
  for /f "usebackq tokens=1,* delims==" %%a in (`findstr /b "HA_HOST= HA_PORT=" .env`) do (
    if "%%a"=="HA_HOST" set HOST=%%b
    if "%%a"=="HA_PORT" set PORT=%%b
  )
)
echo AgentCare on http://localhost:%PORT%
python -m uvicorn app.main:app --app-dir backend --host %HOST% --port %PORT%
