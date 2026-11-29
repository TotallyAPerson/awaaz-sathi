@echo off
REM Checks the real Eidos live-call stream with the key in .env (uses a few seconds of credits).
cd /d "%~dp0"
python live_selftest.py %*
if errorlevel 9009 py live_selftest.py %*
pause
