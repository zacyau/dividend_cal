@echo off
REM one-click start: create venv (first run) -> install deps -> run, default http://127.0.0.1:8000
cd /d "%~dp0"
if not exist .venv ( python -m venv .venv )
call .venv\Scripts\activate.bat
python -m pip install -q -r requirements.txt
python run.py
