@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Usage: run_web_studio.bat [--workspace D:\path	o\workspace]   (or set VF_WORKSPACE first)
start "" "http://localhost:8765"
python flow_web_studio.py --port 8765 %*
pause
