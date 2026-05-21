@echo off
echo ========================================
echo        DNGO PIPELINE - CRAWL
echo ========================================

cd /d "%~dp0"

REM Kích hoạt virtual environment nếu có
if exist venv\Scripts\activate.bat (
    call venv\Scripts\activate.bat
) else (
    echo [WARN] Khong tim thay virtualenv. Dung Python he thong...
)

python -m src.crawler

echo.
echo Hoan thanh crawl!
pause