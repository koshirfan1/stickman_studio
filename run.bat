@echo off
cd /d "%~dp0"
if not exist venv ( python -m venv venv )
call venv\Scripts\activate
pip install -r backend\requirements.txt
if not exist electron\node_modules ( call npm run install:electron )
call npm start
pause
