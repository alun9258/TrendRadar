@echo off
chcp 65001 >nul

echo ============================================================
echo   TrendRadar MCP Server (HTTP 模式)
echo ============================================================
echo.

REM 检查虚拟环境
if not exist ".venv\Scripts\python.exe" (
    echo ❌ [错误] 虚拟环境未找到
    echo 请先运行 setup-windows.bat 或 setup-windows-en.bat 进行部署
    echo.
    pause
    exit /b 1
)

echo [模式] HTTP (适合远程访问)
echo [地址] http://localhost:3333/mcp
echo [提示] 按 Ctrl+C 停止服务
echo [安全] 服务无鉴权，默认仅监听 127.0.0.1；如需远程访问请设置 MCP_HTTP_HOST 并自行加鉴权/反向代理
echo.

if "%MCP_HTTP_HOST%"=="" set MCP_HTTP_HOST=127.0.0.1
if "%MCP_HTTP_PORT%"=="" set MCP_HTTP_PORT=3333

uv run python -m mcp_server.server --transport http --host %MCP_HTTP_HOST% --port %MCP_HTTP_PORT%

pause
