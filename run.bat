@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.10 or newer and add it to PATH.
    pause
    exit /b 1
)

if not exist "venv\Scripts\python.exe" (
    python -m venv venv
    if errorlevel 1 goto setup_failed
)

"venv\Scripts\python.exe" -m pip install -r "backend\requirements.txt"
if errorlevel 1 goto setup_failed

if not exist "electron\node_modules\electron\package.json" (
    pushd electron
    call npm install
    if errorlevel 1 (
        popd
        goto setup_failed
    )
    popd
)

call npm start
exit /b %ERRORLEVEL%

:setup_failed
echo Setup failed. Review the error above and try again.
pause
exit /b 1
