@echo off
chcp 65001 >nul
cd /d "%~dp0"
"%~dp0runtime\python\python.exe" -B "%~dp0scripts\layout_workflow.py" --shell
pause
