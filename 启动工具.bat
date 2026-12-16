@echo off
cd /d "%~dp0"
start "" pythonw.exe "%~dp0electrochem_toolkit.py"
if errorlevel 1 (
    start "" python.exe "%~dp0electrochem_toolkit.py"
)
