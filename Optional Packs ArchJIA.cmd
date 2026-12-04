@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  "%~dp0runtime\python\python.exe" -B "%~dp0scripts\optional_packs.py" --help
) else (
  "%~dp0runtime\python\python.exe" -B "%~dp0scripts\optional_packs.py" %*
)
set "ARCHJIA_RESULT=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %ARCHJIA_RESULT%
