#requires -Version 5.1
<#
.SYNOPSIS
  Rebuild the local MOVO overlay images from repo source and restart the stack.

.DESCRIPTION
  Replaces the old `docker cp` workflow with reproducible local images:

    1. For each backend service (chat-api, admin-api, runtime-host) compute the
       source delta against the fork base commit (-BaseRef, default 305ec75):
       tracked modifications since that commit + untracked files in the working
       tree. Stage only those files into deploy/local-overlay/.build/<service>/.
    2. `docker build` an overlay image: FROM the ACR `latest` image (pinned by
       its local RepoDigest when available) + COPY the staged delta to the
       container's real path (/app/app or /app/src).
    3. Optionally build the frontend dist (pnpm) and frontend overlay images
       when deploy/local-overlay/<app>.Dockerfile exists (skip with -SkipFrontend).
    4. `docker compose up -d` (docker-compose.yml + docker-compose.override.yml)
       and wait until chat-api / admin-api / dsh-runtime-host are healthy.

  The ACR `latest` images are NEWER than the fork base for a few upstream files.
  That is why only the fork delta is overlaid and never the whole app/ tree.

.PARAMETER BaseRef
  Git commit the ACR `latest` images were originally based on (default 305ec75).

.PARAMETER RegistryPrefix
  Registry prefix without the service suffix (default registry.cn-beijing.aliyuncs.com/himovo-cn/movo).

.PARAMETER LocalTag
  Tag used for the local overlay images (default `local`).

.PARAMETER Services
  Backend services to rebuild. Default: all three.

.PARAMETER SkipFrontend
  Do not build frontend dist / frontend overlay images (backend-only rebuild).

.PARAMETER SkipInstall
  Do not run `pnpm install` when an app has no node_modules (fail instead).

.PARAMETER SkipUp
  Build images only; do not run `docker compose up -d`.

.PARAMETER SkipChecks
  Skip the post-build syntax checks (python compileall / node --check).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy/local-overlay/build.ps1

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy/local-overlay/build.ps1 -SkipFrontend
#>
[CmdletBinding()]
param(
    [string]$BaseRef = '305ec75',
    [string]$RegistryPrefix = 'registry.cn-beijing.aliyuncs.com/himovo-cn/movo',
    [string]$LocalTag = 'local',
    [string]$NodePath = $env:MOVO_NODE_PATH,
    [string]$PnpmPath = $env:MOVO_PNPM_PATH,
    [ValidateSet('chat-api', 'admin-api', 'runtime-host', 'document-parser')]
    [string[]]$Services = @('chat-api', 'admin-api', 'runtime-host', 'document-parser'),
    [switch]$SkipFrontend,
    [switch]$SkipInstall,
    [switch]$SkipUp,
    [switch]$SkipChecks,
    [int]$HealthTimeoutSec = 300
)

$ErrorActionPreference = 'Stop'
$script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$script:StageRoot = Join-Path $PSScriptRoot '.build'
$script:ComposeFiles = @('-f', (Join-Path $script:RepoRoot 'docker-compose.yml'))
$overrideFile = Join-Path $script:RepoRoot 'docker-compose.override.yml'
if (Test-Path $overrideFile) { $script:ComposeFiles += @('-f', $overrideFile) }

$ServiceSpecs = [ordered]@{
    'chat-api' = @{
        ImageName        = 'chat-api'
        ComposeName      = 'chat-api'
        SourceDir        = 'services/chat-api/app'
        LayoutDir        = 'app'
        GuardDir         = 'services/chat-api'
        # dsh/ is handled by the runtime-host service (or reported separately).
        # tests/ and scripts/ (one-off maintenance scripts, e.g.
        # scripts/backfill_legacy_assets.py) are not part of the runtime image
        # (Dockerfile copies app/ only).
        # requirements.txt is not copied by the overlay (app/ only): extra Python
        # deps (e.g. redis==5.0.8) are installed by chat-api.Dockerfile at image
        # build time, so it must not trip the outside-SourceDir guard.
        ExcludeFromGuard = @('services/chat-api/dsh/', 'services/chat-api/tests/', 'services/chat-api/scripts/', 'services/chat-api/requirements.txt')
    }
    'admin-api' = @{
        ImageName        = 'admin-api'
        ComposeName      = 'admin-api'
        SourceDir        = 'services/admin-api/app'
        LayoutDir        = 'app'
        GuardDir         = 'services/admin-api'
        # tests/ is not part of the runtime image (Dockerfile copies app/ only).
        # requirements.txt adds the optional `xhs` collector (lazy-imported by
        # app/hot_notes/provider.py); like chat-api it is not copied by the
        # overlay, so it must not trip the outside-SourceDir guard.
        ExcludeFromGuard = @('services/admin-api/tests/', 'services/admin-api/requirements.txt')
    }
    'runtime-host' = @{
        ImageName        = 'dsh-runtime-host'
        ComposeName      = 'dsh-runtime-host'
        SourceDir        = 'services/chat-api/dsh/runtime-host/src'
        LayoutDir        = 'src'
        GuardDir         = 'services/chat-api/dsh/runtime-host'
        # tests/ is not part of the runtime image (only src/ is staged into the
        # overlay); editing or adding a runtime-host unit test must not require
        # a full image rebuild.
        ExcludeFromGuard = @('services/chat-api/dsh/runtime-host/tests/')
    }
    'document-parser' = @{
        ImageName        = 'document-parser'
        ComposeName      = 'document-api'
        SourceDir        = 'services/document-parser/app'
        LayoutDir        = 'app'
        GuardDir         = 'services/document-parser'
        # tests/ is not part of the runtime image; .env.example is docs only;
        # requirements.txt only adds httpx (already in the base image).
        ExcludeFromGuard = @('services/document-parser/tests/', 'services/document-parser/requirements.txt', 'services/document-parser/.env.example')
    }
}

# Native commands write progress/warnings to stderr; Windows PowerShell 5.1
# turns stderr into a terminating error when $ErrorActionPreference is Stop.
# Run every native command with a local Continue preference and check the exit
# code explicitly.
function Invoke-Native {
    param([string]$FilePath, [string[]]$Arguments, [switch]$Capture)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        if ($Capture) {
            $out = & $FilePath @Arguments 2>$null
            $code = $LASTEXITCODE
        } else {
            & $FilePath @Arguments
            $code = $LASTEXITCODE
            $out = @()
        }
    } finally {
        $ErrorActionPreference = $prev
    }
    return [pscustomobject]@{ ExitCode = $code; Output = @($out) }
}

function Invoke-Git {
    param([string[]]$GitArgs)
    $r = Invoke-Native -FilePath 'git' -Arguments (@('-C', $script:RepoRoot) + $GitArgs) -Capture
    if ($r.ExitCode -ne 0) { throw "git $($GitArgs -join ' ') failed (exit $($r.ExitCode))" }
    return @($r.Output | Where-Object { $_ -ne $null -and "$_" -ne '' })
}

# Stream a native command's output to the console and return its exit code.
function Invoke-Streaming {
    param([string]$FilePath, [string[]]$Arguments)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $FilePath @Arguments | Out-Host
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    return $code
}

function Get-ChangedFiles {
    param([string]$Path)
    return [pscustomobject]@{
        Modified  = @(Invoke-Git @('diff', '--name-only', '--diff-filter=ACMR', $BaseRef, '--', $Path))
        Deleted   = @(Invoke-Git @('diff', '--name-only', '--diff-filter=D', $BaseRef, '--', $Path))
        Untracked = @(Invoke-Git @('ls-files', '--others', '--exclude-standard', '--', $Path))
    }
}

function Test-Excluded {
    param([string]$File, [string[]]$Prefixes)
    foreach ($p in @($Prefixes)) {
        if ($p -and $File.StartsWith($p)) { return $true }
    }
    return $false
}

# Pin the base image to the digest currently behind <prefix>-<svc>:latest so a
# rebuild does not silently pick up a different `latest` that is pulled later.
function Resolve-BaseImage {
    param([string]$LatestTag)
    $repo = $LatestTag.Substring(0, $LatestTag.LastIndexOf(':'))
    $r = Invoke-Native -FilePath 'docker' -Arguments @('image', 'inspect', $LatestTag, '--format', '{{index .RepoDigests 0}}') -Capture
    if ($r.ExitCode -eq 0 -and $r.Output.Count -gt 0) {
        $digest = "$($r.Output[0])".Trim()
        if ($digest.StartsWith("$repo@sha256:")) { return $digest }
    }
    return $LatestTag
}

function Build-BackendOverlay {
    param([string]$Name)
    $spec = $ServiceSpecs[$Name]
    $latestTag = "$RegistryPrefix-$($spec.ImageName):latest"
    $tag = "$RegistryPrefix-$($spec.ImageName):$LocalTag"

    Write-Host ""
    Write-Host "== [$Name] source delta since $BaseRef" -ForegroundColor Cyan
    $all = Get-ChangedFiles $spec.GuardDir
    $changed = @(@($all.Modified) + @($all.Untracked) | Where-Object { -not (Test-Excluded $_ @($spec.ExcludeFromGuard)) } | Sort-Object -Unique)
    $deleted = @($all.Deleted | Where-Object { -not (Test-Excluded $_ @($spec.ExcludeFromGuard)) })

    if ($deleted.Count -gt 0) {
        throw "[$Name] deleted files since $BaseRef cannot be expressed by an additive overlay: $($deleted -join ', ')"
    }
    $outside = @($changed | Where-Object { -not $_.StartsWith("$($spec.SourceDir)/") })
    if ($outside.Count -gt 0) {
        throw "[$Name] changed files outside $($spec.SourceDir) need a full image rebuild (not an overlay): $($outside -join ', ')"
    }
    if ($changed.Count -eq 0) {
        Write-Warning "[$Name] no source changes since $BaseRef - nothing to overlay, skipping."
        return $null
    }

    $stage = Join-Path $script:StageRoot $Name
    if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
    New-Item -ItemType Directory -Force -Path $stage | Out-Null

    foreach ($f in $changed) {
        $rel = $f.Substring($spec.SourceDir.Length + 1)
        $dst = Join-Path $stage (Join-Path $spec.LayoutDir $rel)
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
        Copy-Item -LiteralPath (Join-Path $script:RepoRoot $f) -Destination $dst -Force
        Write-Host "   + $f"
    }

    # t15: chat-api installs redis-py fully offline from wheels vendored in the
    # repo (deploy/local-overlay/vendor, pinned by SHA256SUMS). They must be in
    # the docker build context next to the staged app/ delta.
    $vendorSrc = Join-Path $PSScriptRoot 'vendor'
    if (@('chat-api', 'admin-api', 'document-parser') -contains $Name -and (Test-Path -LiteralPath $vendorSrc)) {
        $vendorDst = Join-Path $stage 'vendor'
        Copy-Item -LiteralPath $vendorSrc -Destination $vendorDst -Recurse -Force
        $vendorCount = @(Get-ChildItem -LiteralPath $vendorDst -File).Count
        Write-Host "   + deploy/local-overlay/vendor ($vendorCount files, offline wheels)"
    }

    $baseImage = Resolve-BaseImage $latestTag
    $head = @(Invoke-Git @('rev-parse', 'HEAD'))[0]
    $manifest = @(
        "service: $Name"
        "base_ref: $BaseRef"
        "base_image: $baseImage"
        "local_tag: $tag"
        "repo_head: $head"
        "built_at: $(Get-Date -Format o)"
        "files:"
    ) + @($changed | ForEach-Object { "  $_" })
    Set-Content -LiteralPath (Join-Path $stage 'MANIFEST.txt') -Value $manifest -Encoding UTF8

    Write-Host "== [$Name] docker build -> $tag (base: $baseImage)" -ForegroundColor Cyan
    $dockerfile = Join-Path $PSScriptRoot "$Name.Dockerfile"
    $code = Invoke-Streaming -FilePath 'docker' -Arguments @('build', '-f', $dockerfile, '--build-arg', "BASE_IMAGE=$baseImage", '-t', $tag, $stage)
    if ($code -ne 0) { throw "[$Name] docker build failed (exit $code)" }

    if (-not $SkipChecks) {
        if ($Name -eq 'runtime-host') {
            foreach ($f in $changed) {
                $rel = $f.Substring($spec.SourceDir.Length + 1)
                if ($rel.EndsWith('.mjs') -or $rel.EndsWith('.js')) {
                    $code = Invoke-Streaming -FilePath 'docker' -Arguments @('run', '--rm', '--entrypoint', 'node', $tag, '--check', "/app/$($spec.LayoutDir)/$rel")
                    if ($code -ne 0) { throw "[$Name] node --check failed for $rel" }
                }
            }
        } else {
            $code = Invoke-Streaming -FilePath 'docker' -Arguments @('run', '--rm', '--entrypoint', 'python', $tag, '-c', "import compileall,sys; sys.exit(0 if compileall.compile_dir('/app/app', quiet=1) else 1)")
            if ($code -ne 0) { throw "[$Name] python compileall failed inside the image" }
        }
        Write-Host "== [$Name] syntax check passed" -ForegroundColor Green
    }

    return [pscustomobject]@{ Name = $Name; Tag = $tag; Files = $changed.Count; BaseImage = $baseImage }
}

function Resolve-NodeAndPnpm {
    # NOTE: PowerShell functions get a copy of the parent scope variables, so
    # the resolved paths must be written back to the script scope explicitly
    # (Invoke-Pnpm / Build-Frontend read $script:NodePath / $script:PnpmPath).
    if (-not $script:NodePath -or -not (Test-Path $script:NodePath)) {
        $cmd = Get-Command node -ErrorAction SilentlyContinue
        if ($cmd) { $script:NodePath = $cmd.Source }
    }
    if (-not $script:NodePath -or -not (Test-Path $script:NodePath)) {
        $fallback = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe'
        if (Test-Path $fallback) { $script:NodePath = $fallback }
    }
    if (-not $script:NodePath -or -not (Test-Path $script:NodePath)) {
        throw "node not found. Pass -NodePath <node.exe> or set MOVO_NODE_PATH."
    }
    if (-not $script:PnpmPath -or -not (Test-Path $script:PnpmPath)) {
        $cmd = Get-Command pnpm -ErrorAction SilentlyContinue
        if ($cmd) { $script:PnpmPath = $cmd.Source }
    }
    if (-not $script:PnpmPath -or -not (Test-Path $script:PnpmPath)) {
        # node\bin\node.exe -> node -> dependencies
        $deps = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $script:NodePath))
        $fallback = Join-Path $deps 'pnpm\bin\pnpm.cjs'
        if (Test-Path $fallback) { $script:PnpmPath = $fallback }
    }
    if (-not $script:PnpmPath -or -not (Test-Path $script:PnpmPath)) {
        throw "pnpm not found. Pass -PnpmPath <pnpm.cjs|pnpm> or set MOVO_PNPM_PATH."
    }
}

function Invoke-Pnpm {
    param([string[]]$PnpmArgs, [switch]$AllowFail)
    # pnpm runs package.json scripts through a shell, which needs `node` on
    # PATH. The bundled node is not on the system PATH, so prepend its folder.
    $nodeDir = Split-Path -Parent $script:NodePath
    $prevPath = $env:PATH
    $env:PATH = "$nodeDir;$prevPath"
    try {
        if ($script:PnpmPath -match '\.(cjs|mjs|js)$') {
            $code = Invoke-Streaming -FilePath $script:NodePath -Arguments (@($script:PnpmPath) + $PnpmArgs)
        } else {
            $code = Invoke-Streaming -FilePath $script:PnpmPath -Arguments $PnpmArgs
        }
    } finally {
        $env:PATH = $prevPath
    }
    if ($code -ne 0 -and -not $AllowFail) { throw "pnpm $($PnpmArgs -join ' ') failed (exit $code)" }
    return $code
}

function Build-Frontend {
    Resolve-NodeAndPnpm
    Write-Host ""
    Write-Host "== frontend: node=$script:NodePath" -ForegroundColor Cyan
    Write-Host "== frontend: pnpm=$script:PnpmPath" -ForegroundColor Cyan

    foreach ($app in @('user-web', 'admin-web')) {
        $appDir = Join-Path $script:RepoRoot "apps/$app"
        if (-not (Test-Path (Join-Path $appDir 'node_modules'))) {
            if ($SkipInstall) { throw "apps/$app has no node_modules and -SkipInstall was given." }
            Write-Host "== [apps/$app] pnpm install" -ForegroundColor Cyan
            # pnpm may exit 1 on "ignored build scripts" (esbuild/vue-demi)
            # even though the dependencies are usable; only fail if the
            # install really left no node_modules behind.
            Invoke-Pnpm @('--dir', $appDir, 'install', '--no-frozen-lockfile') -AllowFail | Out-Null
            if (-not (Test-Path (Join-Path $appDir 'node_modules'))) { throw "apps/$app pnpm install produced no node_modules" }
        }
        Write-Host "== [apps/$app] pnpm run build (dist)" -ForegroundColor Cyan
        # verifyDepsBeforeRun: pnpm would otherwise re-run an install check
        # before the script and fail on the same ignored-build-scripts exit.
        Invoke-Pnpm @('--dir', $appDir, '--config.verifyDepsBeforeRun=false', 'run', 'build')
        if (-not (Test-Path (Join-Path $appDir 'dist'))) { throw "apps/$app build produced no dist/ directory" }
    }

    # Frontend overlay images: Dockerfile contract is
    #   FROM <prefix>-<app>:latest  +  COPY dist/ /usr/share/nginx/html/
    # The build context is a staged copy of apps/<app>/dist
    # (deploy/local-overlay/.build/frontend/<app>), NOT apps/<app> itself:
    # apps/<app>/.dockerignore excludes dist/, which would silently build an
    # image with the old bundle only.
    foreach ($app in @('user-web', 'admin-web')) {
        $dockerfile = Join-Path $PSScriptRoot "$app.Dockerfile"
        if (-not (Test-Path $dockerfile)) {
            Write-Warning "deploy/local-overlay/$app.Dockerfile not found - dist/ built, image not built (add it when the frontend overlay lands)."
            continue
        }
        $stage = Join-Path $script:StageRoot "frontend\$app"
        if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
        New-Item -ItemType Directory -Force -Path $stage | Out-Null
        Copy-Item -Recurse -Force (Join-Path $script:RepoRoot "apps/$app/dist") (Join-Path $stage 'dist')
        # $RegistryPrefix already ends with the product name (…/movo), so the
        # image is <prefix>-<app> (…/movo-user-web), same as the compose file.
        $latestTag = "$RegistryPrefix-$app`:latest"
        $tag = "$RegistryPrefix-$app`:$LocalTag"
        $baseImage = Resolve-BaseImage $latestTag
        Write-Host "== [apps/$app] docker build -> $tag" -ForegroundColor Cyan
        $code = Invoke-Streaming -FilePath 'docker' -Arguments @('build', '-f', $dockerfile, '--build-arg', "BASE_IMAGE=$baseImage", '-t', $tag, $stage)
        if ($code -ne 0) { throw "[apps/$app] docker build failed (exit $code)" }
    }
}

function Invoke-ComposeUp {
    Write-Host ""
    Write-Host "== docker compose up -d" -ForegroundColor Cyan
    $code = Invoke-Streaming -FilePath 'docker' -Arguments (@('compose') + @($script:ComposeFiles) + @('up', '-d'))
    if ($code -ne 0) { throw "docker compose up -d failed (exit $code)" }
}

function Invoke-ComposeRecreateBuilt {
    # `docker compose up -d` keeps a container that is already Running even when
    # the :local image it was created from has just been rebuilt (compose compares
    # the service config, not the image digest). Force-recreate exactly the
    # services whose images this run rebuilt (all stateless) so "image == container"
    # holds after a single build.ps1 run; every other container is left untouched.
    param([string[]]$Names)
    if (-not $Names -or $Names.Count -eq 0) { return }
    Write-Host ""
    Write-Host "== docker compose up -d --force-recreate --no-deps $($Names -join ', ')" -ForegroundColor Cyan
    $code = Invoke-Streaming -FilePath 'docker' -Arguments (@('compose') + @($script:ComposeFiles) + @('up', '-d', '--force-recreate', '--no-deps') + $Names)
    if ($code -ne 0) { throw "docker compose up -d --force-recreate failed (exit $code)" }
}

function Wait-Healthy {
    param([string[]]$Names)
    Write-Host "== waiting for healthy: $($Names -join ', ')" -ForegroundColor Cyan
    $deadline = (Get-Date).AddSeconds($HealthTimeoutSec)
    while ($true) {
        $allHealthy = $true
        $parts = @()
        foreach ($svc in $Names) {
            $ps = Invoke-Native -FilePath 'docker' -Arguments (@('compose') + @($script:ComposeFiles) + @('ps', '-q', $svc)) -Capture
            $id = @($ps.Output) | Select-Object -First 1
            if (-not $id) { $allHealthy = $false; $parts += "$svc=missing"; continue }
            $stateR = Invoke-Native -FilePath 'docker' -Arguments @('inspect', $id, '--format', '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}') -Capture
            $state = @($stateR.Output) | Select-Object -First 1
            if ($state -ne 'healthy') { $allHealthy = $false }
            $imageR = Invoke-Native -FilePath 'docker' -Arguments @('inspect', $id, '--format', '{{.Config.Image}}') -Capture
            $image = @($imageR.Output) | Select-Object -First 1
            $parts += "$svc=$state($image)"
        }
        Write-Host ("   " + ($parts -join '  '))
        if ($allHealthy) { return }
        if ((Get-Date) -gt $deadline) { throw "timed out waiting for healthy: $($parts -join ', ')" }
        Start-Sleep -Seconds 5
    }
}

function Invoke-GatewayReload {
    # Gateway nginx resolves upstream host names once at startup. Rebuilt
    # containers get new IPs, so without a reload /assets/* and SPA routes can
    # silently be served by the wrong frontend (HTTP 200 HTML for a JS chunk).
    Write-Host ""
    Write-Host "== reload gateway nginx (refresh upstream DNS)" -ForegroundColor Cyan
    $ps = Invoke-Native -FilePath 'docker' -Arguments (@('compose') + @($script:ComposeFiles) + @('ps', '-q', 'gateway')) -Capture
    $id = @($ps.Output) | Select-Object -First 1
    if (-not $id) { Write-Host "   gateway container not found; skipped" -ForegroundColor DarkYellow; return }
    $test = Invoke-Streaming -FilePath 'docker' -Arguments @('exec', $id, 'nginx', '-t')
    if ($test -ne 0) { throw "gateway nginx -t failed (exit $test)" }
    $code = Invoke-Streaming -FilePath 'docker' -Arguments @('exec', $id, 'nginx', '-s', 'reload')
    if ($code -ne 0) { throw "gateway nginx reload failed (exit $code)" }
    Write-Host "   gateway reloaded" -ForegroundColor Green
}

# ---------------------------------------------------------------------------

Write-Host "MOVO local overlay build" -ForegroundColor Green
Write-Host "  repo:     $($script:RepoRoot)"
Write-Host "  base ref: $BaseRef"
Write-Host "  images:   $RegistryPrefix-*:$LocalTag"
Write-Host "  services: $($Services -join ', ')"

$built = @()
foreach ($svc in $Services) {
    $info = Build-BackendOverlay $svc
    if ($info) { $built += $info }
}

if (-not $SkipFrontend) {
    Build-Frontend
} else {
    Write-Host ""
    Write-Host "== frontend skipped (-SkipFrontend)" -ForegroundColor DarkYellow
}

if (-not $SkipUp) {
    Invoke-ComposeUp
    $composeNames = @($Services | ForEach-Object { $ServiceSpecs[$_].ComposeName })
    if (-not $SkipFrontend) {
        foreach ($app in @('user-web', 'admin-web')) {
            if (Test-Path (Join-Path $PSScriptRoot "$app.Dockerfile")) { $composeNames += $app }
        }
    }
    Invoke-ComposeRecreateBuilt -Names $composeNames
    Wait-Healthy -Names $composeNames
    Invoke-GatewayReload
} else {
    Write-Host ""
    Write-Host "== compose up skipped (-SkipUp)" -ForegroundColor DarkYellow
}

Write-Host ""
Write-Host "Summary:" -ForegroundColor Green
foreach ($b in $built) {
    Write-Host ("  {0,-14} {1}  ({2} files, base {3})" -f $b.Name, $b.Tag, $b.Files, $b.BaseImage)
}
if ($built.Count -eq 0) { Write-Host "  (no backend overlay images were rebuilt)" }
