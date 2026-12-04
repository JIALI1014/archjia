@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  "%~dp0runtime\python\python.exe" -B "%~dp0scripts\maintenance.py" --action status
) else (
  "%~dp0runtime\python\python.exe" -B "%~dp0scripts\maintenance.py" --action inspect-update --package "%~1"
)
pause
