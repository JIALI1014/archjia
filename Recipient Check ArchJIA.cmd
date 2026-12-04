@echo off
cd /d "%~dp0"
"%~dp0runtime\python\python.exe" -B "%~dp0scripts\recipient_acceptance.py" --phase after-install --environment independent-windows --inspect-hosts
set "ARCHJIA_RECIPIENT_EXIT=%ERRORLEVEL%"
pause
exit /b %ARCHJIA_RECIPIENT_EXIT%
