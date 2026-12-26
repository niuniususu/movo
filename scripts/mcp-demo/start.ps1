# T-0110c: start the local MCP demo server (Streamable HTTP, port 17899 by default).
# Usage:  powershell -ExecutionPolicy Bypass -File scripts/mcp-demo/start.ps1
#         powershell -ExecutionPolicy Bypass -File scripts/mcp-demo/start.ps1 -Port 17899 -Python C:\Path\python.exe
param(
    [int]$Port = 17899,
    [string]$Python = "",
    [string]$StateDir = "",
    [string]$Key = ""
)

$ErrorActionPreference = "Stop"
if (-not $StateDir) { $StateDir = Join-Path $PSScriptRoot ".runtime" }
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
$pidFile = Join-Path $StateDir "server.pid"
$logFile = Join-Path $StateDir "server.log"
$outFile = Join-Path $StateDir "server.stdout.log"
$healthUrl = "http://127.0.0.1:$Port/health"

function Test-Health {
    try {
        $r = Invoke-WebRequest -Uri $healthUrl -UseBasicParsing -TimeoutSec 2
        return ($r.StatusCode -eq 200 -and $r.Content -match '"server":\s*"movo-mcp-demo"')
    } catch { return $false }
}

if (Test-Health) {
    Write-Host "movo-mcp-demo already healthy at $healthUrl"
    if (Test-Path $pidFile) { Write-Host ("pid file: " + $pidFile + " -> " + (Get-Content $pidFile -ErrorAction SilentlyContinue)) }
    exit 0
}

if (-not $Python) {
    $candidate = Get-Command python -ErrorAction SilentlyContinue
    if ($candidate) { $Python = $candidate.Source }
}
if (-not $Python) { throw "Python 3 not found. Pass -Python <path to python.exe>." }

$server = Join-Path $PSScriptRoot "server.py"
if (-not (Test-Path $server)) { throw "Missing $server" }

if ($Key) { $env:MOVO_MCP_DEMO_KEY = $Key }
$env:PYTHONUNBUFFERED = "1"
$env:PYTHONIOENCODING = "utf-8"
$argsList = @("-u", $server, "--host", "0.0.0.0", "--port", "$Port")
$proc = Start-Process -FilePath $Python -ArgumentList $argsList -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $outFile -RedirectStandardError $logFile
Set-Content -Path $pidFile -Value $proc.Id -Encoding ascii

$deadline = (Get-Date).AddSeconds(15)
while ((Get-Date) -lt $deadline) {
    if (Test-Health) {
        Write-Host "movo-mcp-demo started (pid $($proc.Id)) at http://0.0.0.0:$Port/mcp"
        Write-Host "health: $healthUrl ; logs: $logFile ; state: $StateDir"
        exit 0
    }
    if ($proc.HasExited) { break }
    Start-Sleep -Milliseconds 300
}
Write-Warning "Server did not become healthy. Logs: $logFile / $outFile"
if (Test-Path $logFile) { Get-Content $logFile -Tail 20 -ErrorAction SilentlyContinue }
exit 1
