$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
Set-Content -LiteralPath (Join-Path $projectDir 'runtime/public-disabled.flag') -Value 'Public access stopped by user'
$pidFile = Join-Path $projectDir 'runtime/cloudflared.pid'
if (Test-Path -LiteralPath $pidFile) {
    $tunnelProcess = Get-Process -Id ([int](Get-Content -LiteralPath $pidFile)) -ErrorAction SilentlyContinue
    if ($tunnelProcess -and $tunnelProcess.Path -eq (Get-Command cloudflared).Source) {
        Stop-Process -Id $tunnelProcess.Id
        Write-Output 'Đã tắt tunnel công khai. Dịch vụ localhost vẫn hoạt động.'
    }
}
