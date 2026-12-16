@echo off
cd /d "%~dp0.."
python -m venv .venv || (echo Python 3.10+ is required & exit /b 1)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
pip install -r requirements.txt || exit /b 1
if not exist .env copy .env.example .env >nul
echo.
echo Checking Ollama...
where ollama >nul 2>nul && (ollama list) || echo !! Ollama not found. The app still works in offline mode.
echo If the model is missing run:  ollama pull qwen2.5:3b-instruct
echo Setup done. Start the app with scripts\run.bat
