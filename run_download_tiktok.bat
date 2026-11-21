@echo off
chcp 65001 > nul
echo ======================================================
echo    KHỞI CHẠY TOOL TẢI VIDEO TIKTOK KHÔNG LOGO
echo ======================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [LỖI] Máy tính chưa cài đặt Python hoặc chưa thêm Python vào PATH.
    echo Vui lòng cài đặt Python từ https://www.python.org/
    pause
    exit /b
)

python download_tiktok.py
echo.
pause
