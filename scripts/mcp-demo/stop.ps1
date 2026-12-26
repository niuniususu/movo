# T-0110c: stop the local MCP demo server started by start.ps1.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts/mcp-demo/stop.ps1
param([string]$StateDir = "")

$ErrorActionPreference = "Stop"
if (-not $StateDir) { $StateDir = Join-Path $PSScriptRoot ".runtime" }
$pidFile = Join-Path $StateDir "server.pid"
if (-not (Test-Path $pidFile)) {
    Write-Host "No pid file at $pidFile (server not started by start.ps1?)"
    exit 0
}
$serverPid = 0
[void][int]::TryParse((Get-Content $pidFile -Raw).Trim(), [ref]$serverPid)
if ($serverPid -le 0) { Write-Warning "Invalid pid in $pidFile"; exit 1 }
$proc = Get-Process -Id $serverPid -ErrorAction SilentlyContinue
if ($proc) {
    if ($proc.ProcessName -notmatch '^(python|py)') {
        Write-Warning "pid $serverPid is '$($proc.ProcessName)', not python; refusing to stop it."
        exit 1
    }
    Stop-Process -Id $serverPid -Force
    Write-Host "Stopped movo-mcp-demo pid $serverPid"
} else {
    Write-Host "pid $serverPid is not running"
}
Remove-Item -Force $pidFile -ErrorAction SilentlyContinue
