@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  "%~dp0runtime\python\python.exe" -X utf8 -B "%~dp0scripts\presentation_workflow.py" preflight
  echo.
  echo Read docs\architecture-presentation.md for template, plan, build and validation.
  pause
  exit /b
)
"%~dp0runtime\python\python.exe" -X utf8 -B "%~dp0scripts\presentation_workflow.py" %*
exit /b %ERRORLEVEL%
