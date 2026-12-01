$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
$runtimeDir = Join-Path $projectDir 'runtime'
New-Item -ItemType Directory -Force -Path (Join-Path $runtimeDir 'monitoring') | Out-Null
$pythonBinary = (Get-Command python).Source
& $pythonBinary -c 'import psutil, requests'
if ($LASTEXITCODE -ne 0) { throw 'Cài thư viện trước: python -m pip install -r deploy/requirements-monitor.txt' }
$pidFile = Join-Path $runtimeDir 'host-monitor.pid'
if (Test-Path -LiteralPath $pidFile) {
    $monitorId = [int](Get-Content -LiteralPath $pidFile)
    $existing = Get-CimInstance Win32_Process -Filter "ProcessId=$monitorId" -ErrorAction SilentlyContinue
    if ($existing -and $existing.ExecutablePath -eq $pythonBinary -and $existing.CommandLine.Contains((Join-Path $PSScriptRoot 'host_monitor.py'))) {
        Write-Output 'Bộ giám sát đã chạy.'
        return
    }
}
$scriptFile = Join-Path $PSScriptRoot 'host_monitor.py'
$monitorProcess = Start-Process -FilePath $pythonBinary -ArgumentList @('-u', ('"' + $scriptFile + '"')) -WorkingDirectory $projectDir -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runtimeDir 'host-monitor.stdout.log') -RedirectStandardError (Join-Path $runtimeDir 'host-monitor.stderr.log') -PassThru
Set-Content -LiteralPath $pidFile -Value $monitorProcess.Id
Write-Output "Đã bật bộ giám sát CPU/RAM/ổ đĩa/Docker (PID $($monitorProcess.Id))."
