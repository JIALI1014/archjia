@echo off
setlocal
"%~dp0runtime\python\python.exe" -B "%~dp0scripts\lifecycle.py" --action disable
echo ArchJIA project connection disabled. Files and models are preserved. Existing processes are not stopped.
pause
