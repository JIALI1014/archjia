@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  start "" "%~dp0docs\architecture-tasks-start.html"
  "%~dp0runtime\python\python.exe" -B "%~dp0scripts\architecture_tasks.py" --help
) else (
  "%~dp0runtime\python\python.exe" -B "%~dp0scripts\architecture_tasks.py" %*
)
set "ARCHJIA_RESULT=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %ARCHJIA_RESULT%
