@echo off
echo ========================================
echo     DNGO PIPELINE - PROCESSOR
echo ========================================

cd /d "%~dp0"

if exist venv\Scripts\activate.bat (
    call venv\Scripts\activate.bat
)

python -m src.processor

echo.
echo Hoan thanh xu ly du lieu!
pause