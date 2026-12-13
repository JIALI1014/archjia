@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
if "%~1"=="" (
  "%~dp0runtime\python\python.exe" -X utf8 -B "%~dp0scripts\delivery_review.py" --human
) else (
  "%~dp0runtime\python\python.exe" -X utf8 -B "%~dp0scripts\delivery_review.py" --human -- "%~1"
)
set "exitcode=%errorlevel%"
echo.
pause
exit /b %exitcode%
