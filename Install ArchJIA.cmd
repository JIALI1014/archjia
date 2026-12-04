@echo off
setlocal
cd /d "%~dp0"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0ArchJIA.Setup.ps1" -Action Install
set "ARCHJIA_RESULT=%ERRORLEVEL%"
pause
exit /b %ARCHJIA_RESULT%
