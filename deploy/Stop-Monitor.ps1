$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $projectDir 'runtime/host-monitor.pid'
if (Test-Path -LiteralPath $pidFile) {
    $monitorId = [int](Get-Content -LiteralPath $pidFile)
    $existing = Get-CimInstance Win32_Process -Filter "ProcessId=$monitorId" -ErrorAction SilentlyContinue
    if ($existing -and $existing.ExecutablePath -eq (Get-Command python).Source -and $existing.CommandLine.Contains((Join-Path $PSScriptRoot 'host_monitor.py'))) {
        Stop-Process -Id $monitorId
        Write-Output 'Đã tắt bộ giám sát. Website vẫn chạy.'
    }
}
