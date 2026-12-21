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
if not exist "%OB_TEST%\server\localhost.crt" (
    ".venv\Scripts\python.exe" officebridge_i18n.py --message launch.first
    pause
    exit /b 1
)
set "LOCALAPPDATA=%OB_TEST%\profile"
".venv\Scripts\python.exe" officebridge_i18n.py --message launch.share
echo "%OB_TEST%\share"
set "PREP=import json, os, sys; from pathlib import Path;"
set "PREP=%PREP% root=Path(os.environ['OB_TEST']); profile=root/'profile'; home=profile/'OfficeBridge';"
set "PREP=%PREP% share=root/'share'; cert=root/'server'/'localhost.crt'; cfg=home/'settings.json';"
set "PREP=%PREP% paths=[root,root/'server',cert,profile,home,share,cfg,home/'agent.lock',home/'state.json'];"
set "PREP=%PREP% unsafe=not root.is_absolute() or root.resolve().is_relative_to(Path.cwd()) or any(p.is_symlink() or p.is_junction() for p in paths);"
set "PREP=%PREP% unsafe and sys.exit(1); first=not cfg.exists();"
set "PREP=%PREP% defaults=dict(url='https://localhost:18443',folder=str(share),cert=str(cert));"
set "PREP=%PREP% current=defaults if first else json.loads(cfg.read_text(encoding='utf-8'));"
set "PREP=%PREP% any(current.get(k)!=v for k,v in defaults.items()) and sys.exit(1);"
set "PREP=%PREP% [p.mkdir(mode=0o700,exist_ok=True) for p in (profile,home,share) if first];"
set "PREP=%PREP% first and cfg.open('x',encoding='utf-8').write(json.dumps(dict(defaults,interval=10)))"
".venv\Scripts\python.exe" -c "%PREP%"
if errorlevel 1 goto failed
call start_agent.bat
exit /b %errorlevel%

:failed
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" officebridge_i18n.py --message launch.test_agent
) else (
    echo Prepare .venv as described in README.md
)
pause
exit /b 1
