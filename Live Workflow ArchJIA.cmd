@echo off
setlocal
"%~dp0runtime\python\python.exe" -X utf8 -B "%~dp0scripts\live_workflow.py" %*
exit /b %errorlevel%
