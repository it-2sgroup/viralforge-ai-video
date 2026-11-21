@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "%USERPROFILE%\.local\share\short-video-kit\venv\Scripts\python.exe" (
    "%USERPROFILE%\.local\share\short-video-kit\venv\Scripts\python.exe" viral_cloner.py %*
) else (
    python viral_cloner.py %*
)
pause
