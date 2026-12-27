@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PIN=1234
if exist "pin.txt" (
  set /p PIN=<"pin.txt"
)
echo [PC電源コントローラー] Webサーバーを起動します（PIN: %PIN%）
where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py server.py --port 8080 --token "%PIN%"
) else (
  python server.py --port 8080 --token "%PIN%"
)
echo.
pause
