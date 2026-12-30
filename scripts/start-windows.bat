@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
    echo 请先运行 scripts\setup-windows.ps1
    pause
    exit /b 1
)
if defined CNKI_DESK_ENGINE echo 警告：忽略继承的 CNKI_DESK_ENGINE，仅本次传入 --mock 才使用模拟模式。
set "CNKI_DESK_ENGINE=real"
if /i "%~1"=="--mock" (
    set "CNKI_DESK_ENGINE=mock"
) else if not "%~1"=="" (
    echo Usage: scripts\start-windows.bat [--mock]
    exit /b 2
)
if not defined CNKI_DESK_HOST set "CNKI_DESK_HOST=127.0.0.1"
echo   CNKI-Desk  ^|  私人文献工作台  ^|  %CNKI_DESK_ENGINE%
echo   默认本机入口 http://127.0.0.1:8765
echo   请勿公开端口。保持此窗口打开。按 Ctrl+C 停止。
".venv\Scripts\python.exe" -m app.run --port 8765
exit /b %errorlevel%
