@echo off
REM First run: installs the Python packages, creates .env, downloads the speech-to-text model.
cd /d "%~dp0"
if not exist .env copy .env.example .env >nul
set PY=python
python --version >nul 2>&1 || set PY=py
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Could not install the required packages. Check your internet connection and try again.
  pause
  exit /b 1
)
echo.
echo Installing optional speech-to-text for call transcripts (about 150 MB, can take a few minutes)...
%PY% -m pip install -r requirements-transcribe.txt
if errorlevel 1 (
  echo Speech-to-text could not be installed. The app still works; demo clips show sample transcripts.
) else (
  %PY% -c "import transcribe; m = transcribe.get_model(); print('Speech-to-text model ready.' if m else 'Speech-to-text model will download on first use.')"
)
echo.
echo Setup done. Open .env in Notepad and paste your Eidos key after EIDOS_API_KEY= to use live mode.
echo Then double-click live_selftest.bat once to check live calls, and run.bat to start the app.
pause
