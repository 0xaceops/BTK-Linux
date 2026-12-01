$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectDir
if (-not (Test-Path -LiteralPath '.env')) { throw 'Thiếu .env riêng của hệ thống.' }
docker compose up -d --no-build api public
if ($LASTEXITCODE -ne 0) { throw 'Không khởi động được dịch vụ Docker.' }
$originAddress = (& docker compose port public 8080 | Select-Object -First 1)
if ($LASTEXITCODE -ne 0 -or -not $originAddress -or $originAddress.Trim() -notmatch '^127\.0\.0\.1:[0-9]+$') { throw 'Không xác định được cổng web nội bộ.' }
$tunnelOrigin = 'http://' + $originAddress.Trim()
& (Join-Path $PSScriptRoot 'Start-Monitor.ps1')
$runtimeDir = Join-Path $projectDir 'runtime'
New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null
$tunnelBinary = (Get-Command cloudflared).Source
$pidFile = Join-Path $runtimeDir 'cloudflared.pid'
$existing = $null
if (Test-Path -LiteralPath $pidFile) {
    $existing = Get-Process -Id ([int](Get-Content -LiteralPath $pidFile)) -ErrorAction SilentlyContinue
}
if (-not $existing -or $existing.Path -ne $tunnelBinary) {
    $tunnelProcess = Start-Process -FilePath $tunnelBinary -ArgumentList @('tunnel','--url',$tunnelOrigin,'--no-autoupdate') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runtimeDir 'cloudflared.stdout.log') -RedirectStandardError (Join-Path $runtimeDir 'cloudflared.stderr.log') -PassThru
    Set-Content -LiteralPath $pidFile -Value $tunnelProcess.Id
}
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    $logFile = Join-Path $runtimeDir 'cloudflared.stderr.log'
    if (Test-Path -LiteralPath $logFile) {
        $logText = Get-Content -LiteralPath $logFile -Raw
        if ($logText -match 'https://[a-z0-9-]+\.trycloudflare\.com') {
            $publicUrl = $Matches[0]
            Set-Content -LiteralPath (Join-Path $runtimeDir 'public-url.txt') -Value $publicUrl
            $pauseFile = Join-Path $runtimeDir 'public-disabled.flag'
            if (Test-Path -LiteralPath $pauseFile) { Remove-Item -LiteralPath $pauseFile }
            Write-Output "Web: $publicUrl"
            Write-Output "Admin: $publicUrl/admin/login"
            exit 0
        }
    }
    Start-Sleep -Seconds 1
}
throw 'Chưa lấy được URL tunnel; xem runtime/cloudflared.stderr.log.'
