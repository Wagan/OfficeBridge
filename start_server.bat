@echo off
rem Author: Vagan Sarukhanov
rem Company: Magnetoring LLC (Armenia)
rem Email: vagan@magnetoring.am
rem Date: 16.12.2026
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
    echo Prepare .venv as described in README.md
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m server
if errorlevel 1 (
    ".venv\Scripts\python.exe" officebridge_i18n.py --message launch.server
    pause
    exit /b 1
)
