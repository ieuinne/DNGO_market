@echo off
echo ========================================
echo     DNGO PIPELINE - FULL PIPELINE
echo ========================================

cd /d "%~dp0"

echo [1/2] Dang chay Crawler...
call run_crawl.bat

echo.
echo [2/2] Dang chay Processor...
call run_process.bat

echo.
echo ========================================
echo          HOAN THANH TOAN BO PIPELINE
echo ========================================
pause