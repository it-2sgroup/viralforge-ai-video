@echo off
chcp 65001 >nul
cd /d "%~dp0"
start "" "http://localhost:8765"
python flow_web_studio.py --port 8765
pause
