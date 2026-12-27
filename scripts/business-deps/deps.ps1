<#
Business-agent host dependencies (not managed by docker compose).
  status : probe /health of 17893 poster, 17894 trip, 17895 bid, 17896 web-infra
  start  : start every missing dependency hidden, logs under scripts/business-deps/logs
  stop   : stop only the 4 processes this script tracks (pid file) - never touches other services
Usage:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\business-deps\deps.ps1 -Action status|start|stop
#>
param([ValidateSet('status','start','stop')][string]$Action = 'status')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$logDir = Join-Path $PSScriptRoot 'logs'
$pidFile = Join-Path $logDir 'deps-pids.json'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$node = $env:MOVO_NODE_PATH
if (-not $node) { $node = 'D:\develop\dsh\resources\runtime\primary-runtime\dependencies\node\bin\node.exe' }
if (-not (Test-Path $node)) { $node = (Get-Command node -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
$bridgePy = $env:MOVO_WEB_INFRA_PYTHON
if (-not $bridgePy) { $bridgePy = Join-Path $root 'scripts\web-infra\.venv\Scripts\python.exe' }
$deps = @(
  @{ Name='poster';   Port=17893; WorkDir=(Join-Path $root 'scripts\poster-demo'); Exe=$node; Args=@((Join-Path $root 'scripts\poster-demo\mock-service.mjs')); Health='/health' },
  @{ Name='trip';     Port=17894; WorkDir=(Join-Path $root 'scripts\trip-demo');   Exe=$node; Args=@((Join-Path $root 'scripts\trip-demo\mock-service.mjs'));   Health='/health' },
  @{ Name='bid';      Port=17895; WorkDir=(Join-Path $root 'scripts\bid-demo');    Exe=$node; Args=@((Join-Path $root 'scripts\bid-demo\mock-service.mjs'));    Health='/health' },
  @{ Name='web-infra';Port=17896; WorkDir=(Join-Path $root 'scripts\web-infra');  Exe=$bridgePy; Args=@('-u',(Join-Path $root 'scripts\web-infra\bridge.py'),'17896'); Health='/health' }
)
function Get-Health($port) {
  try {
    $r = Invoke-WebRequest -Uri ("http://127.0.0.1:{0}/health" -f $port) -TimeoutSec 2 -UseBasicParsing
    if ($r.StatusCode -eq 200) { $body = $r.Content | ConvertFrom-Json; return @{ ok=$true; service=[string]$body.service; version=[string]$body.version } }
  } catch { }
  return @{ ok=$false }
}
if ($Action -eq 'status') {
  foreach ($d in $deps) {
    $h = Get-Health $d.Port
    $state = if ($h.ok) { 'UP  ' + $h.service + $(if ($h.version) { ' ' + $h.version } else { '' }) } else { 'DOWN' }
    '{0,-10} {1,6}  {2}' -f $d.Name, $d.Port, $state
  }
  exit 0
}
if ($Action -eq 'stop') {
  if (Test-Path $pidFile) {
    $saved = Get-Content $pidFile -Raw | ConvertFrom-Json
    foreach ($p in @($saved)) {
      $proc = Get-Process -Id $p.pid -ErrorAction SilentlyContinue
      if ($proc -and $proc.ProcessName -match 'node|python') { try { Stop-Process -Id $p.pid -Force -ErrorAction Stop; 'stopped {0} pid={1}' -f $p.name, $p.pid } catch { } }
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
  } else { 'no pid file - nothing tracked to stop' }
  exit 0
}
$savedList = @()
if (Test-Path $pidFile) { $savedList = @(Get-Content $pidFile -Raw | ConvertFrom-Json) }
$newList = @()
foreach ($d in $deps) {
  $h = Get-Health $d.Port
  if ($h.ok) { '{0,-10} {1,6}  already UP' -f $d.Name, $d.Port; $newList += @{ name=$d.Name; pid=0; port=$d.Port }; continue }
  if (-not (Test-Path $d.Exe)) { '{0,-10} {1,6}  SKIP: executable not found: {2}' -f $d.Name, $d.Port, $d.Exe; continue }
  if (-not (Test-Path $d.WorkDir)) { ('SKIP: workdir missing: ' + $d.WorkDir); continue }
  $outLog = Join-Path $logDir ($d.Name + '.out.log'); $errLog = Join-Path $logDir ($d.Name + '.err.log')
  $proc = Start-Process -FilePath $d.Exe -ArgumentList $d.Args -WorkingDirectory $d.WorkDir -WindowStyle Hidden -PassThru -RedirectStandardOutput $outLog -RedirectStandardError $errLog
  $newList += @{ name=$d.Name; pid=$proc.Id; port=$d.Port }
  '{0,-10} {1,6}  started pid={2}' -f $d.Name, $d.Port, $proc.Id
}
(ConvertTo-Json @($newList) -Depth 4) | Set-Content -Path $pidFile -Encoding UTF8
Start-Sleep -Seconds 2
$failed = 0
foreach ($d in $deps) { $h = Get-Health $d.Port; if (-not $h.ok) { $failed++; 'WARN {0} port {1} failed /health' -f $d.Name, $d.Port } }
if ($failed -gt 0) { exit 1 }
exit 0