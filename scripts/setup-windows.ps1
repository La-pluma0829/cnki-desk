$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -m venv .venv
    } else {
        & python -m venv .venv
    }
    if ($LASTEXITCODE -ne 0) { throw "无法创建 .venv，请先安装 Python 3.10 或更高版本。" }
}

$PythonExe = Join-Path (Get-Location) ".venv\Scripts\python.exe"
& $PythonExe -c "import sys; sys.exit(int(sys.version_info < (3,10)))"
if ($LASTEXITCODE -ne 0) { throw "当前虚拟环境需要 Python 3.10 或更高版本。" }
& $PythonExe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "依赖安装失败，请检查网络与 Python 版本。" }

$Probe = @'
import sys
from playwright.sync_api import sync_playwright, Error
with sync_playwright() as pw:
    try:
        browser = pw.chromium.launch(channel=sys.argv[1] if len(sys.argv)>1 else None)
        browser.close()
    except Error:
        sys.exit(1)
'@
& $PythonExe -c $Probe msedge
if ($LASTEXITCODE -eq 0) {
    Write-Host "已确认 Edge 可用。" -ForegroundColor Green
} else {
    Write-Host "Edge 不可用，正在安装 Playwright Chromium。"
    & $PythonExe -m playwright install chromium
    if ($LASTEXITCODE -ne 0) { throw "Chromium 安装失败。" }
    & $PythonExe -c $Probe
    if ($LASTEXITCODE -ne 0) { throw "Chromium 无法启动，请检查 Windows 运行环境。" }
}
Write-Host "安装完成。请在交互桌面运行 scripts\start-windows.bat。" -ForegroundColor Green
