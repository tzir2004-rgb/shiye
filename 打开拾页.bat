@echo off
cd /d "%~dp0"
python build.py --open
if errorlevel 1 pause
