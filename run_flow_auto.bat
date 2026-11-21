@echo off
chcp 65001 >nul
cd /d "%~dp0"
python flow_auto.py %*
pause
