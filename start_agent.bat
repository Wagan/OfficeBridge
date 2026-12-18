@echo off
rem Author: Vagan Sarukhanov
rem Company: Magnetoring LLC (Armenia)
rem Email: vagan@magnetoring.am
rem Date: 17.12.2026
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
if not exist ".venv\Scripts\pythonw.exe" (
    echo Подготовьте .venv по инструкции в README.md
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -c "import tkinter,httpx" >nul 2>nul
if errorlevel 1 (
    echo Проверьте Tkinter и requirements-agent.txt по инструкции в README.md
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0agent\desktop.py"
