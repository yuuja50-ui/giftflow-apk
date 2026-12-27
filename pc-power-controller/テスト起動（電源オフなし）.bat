@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [PC電源コントローラー] テストモードでエージェントを起動します（実際には電源操作しません）
where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py pc_agent.py --port 8765 --token agent1234 --dry-run
) else (
  python pc_agent.py --port 8765 --token agent1234 --dry-run
)
echo.
pause
