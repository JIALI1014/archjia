@echo off
setlocal
cd /d "%~dp0"
"%~dp0runtime\python\python.exe" -B "%~dp0scripts\maintenance.py" --action uninstall %*
pause
