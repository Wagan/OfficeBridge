@echo off
rem Author: Vagan Sarukhanov
rem Company: Magnetoring LLC (Armenia)
rem Email: vagan@magnetoring.am
rem Date: 18.12.2026
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not defined LOCALAPPDATA goto failed
if not exist ".venv\Scripts\python.exe" goto failed
set "OB_TEST=%LOCALAPPDATA%\OfficeBridge-Test"
title OfficeBridge - TEST 18443
set "OFFICEBRIDGE_DATA=%OB_TEST%\server"
set "OFFICEBRIDGE_PORT=18443"
set "PREP=import os,sys; from pathlib import Path; root=Path(os.environ['OB_TEST']); data=root/'server';"
set "PREP=%PREP% paths=[root,data,data/'officebridge.db',data/'localhost.crt',data/'localhost.key',data/'objects'];"
set "PREP=%PREP% unsafe=not root.is_absolute() or root.resolve().is_relative_to(Path.cwd()) or any(p.is_symlink() or p.is_junction() for p in paths);"
set "PREP=%PREP% unsafe and sys.exit(1); root.mkdir(mode=0o700,exist_ok=True)"
".venv\Scripts\python.exe" -c "%PREP%"
if errorlevel 1 goto failed
".venv\Scripts\python.exe" officebridge_i18n.py --message launch.address
".venv\Scripts\python.exe" officebridge_i18n.py --message launch.data
echo "%OFFICEBRIDGE_DATA%"
call start_server.bat
exit /b %errorlevel%

:failed
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" officebridge_i18n.py --message launch.test_server
) else (
    echo Prepare .venv as described in README.md
)
pause
exit /b 1
