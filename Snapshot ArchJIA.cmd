@echo off
setlocal
"%~dp0runtime\python\python.exe" -B "%~dp0scripts\lifecycle.py" --action snapshot
pause
