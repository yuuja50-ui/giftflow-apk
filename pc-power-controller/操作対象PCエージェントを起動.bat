@echo off
chcp 65001 >nul
cd /d "%~dp0"
set AGENT_TOKEN=agent1234
if exist "agent_token.txt" (
  set /p AGENT_TOKEN=<"agent_token.txt"
)
echo [PC電源コントローラー] 操作対象PCエージェントを起動します（トークン: %AGENT_TOKEN%）
where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py pc_agent.py --port 8765 --token "%AGENT_TOKEN%"
) else (
  python pc_agent.py --port 8765 --token "%AGENT_TOKEN%"
)
echo.
pause
