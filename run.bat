@echo off
REM Double-click to start Awaaz Sathi, then open http://127.0.0.1:5000
cd /d "%~dp0"
start "" http://127.0.0.1:5000
python app.py
if errorlevel 1 py app.py
pause
