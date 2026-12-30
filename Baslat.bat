@echo off
cd /d "%~dp0"
set PYTHONPATH=%~dp0src
start "" ".venv\Scripts\pythonw.exe" -m backscatter_cleaner.launcher %*
