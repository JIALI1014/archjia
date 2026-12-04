@echo off
setlocal
set "ARCHJIA_SNAPSHOT=%~1"
if not defined ARCHJIA_SNAPSHOT set /p "ARCHJIA_SNAPSHOT=ArchJIA snapshot ID: "
"%~dp0runtime\python\python.exe" -B "%~dp0scripts\lifecycle.py" --action rollback --snapshot "%ARCHJIA_SNAPSHOT%"
pause
