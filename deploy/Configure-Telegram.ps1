$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectDir
Write-Output 'Tạo bot riêng bằng /newbot tại https://t.me/BotFather. Không gửi token vào chat.'
python (Join-Path $PSScriptRoot 'host_monitor.py') --configure-telegram
if ($LASTEXITCODE -ne 0) { throw 'Chưa kết nối Telegram. Kiểm tra hướng dẫn phía trên.' }
$settingsFile = Join-Path $projectDir 'runtime/telegram-monitor.json'
$userSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls $settingsFile /inheritance:r /grant:r ('*' + $userSid + ':(F)') '*S-1-5-18:(F)' '*S-1-5-32-544:(F)' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Đã lưu cấu hình nhưng chưa giới hạn được quyền đọc tệp token.' }
& (Join-Path $PSScriptRoot 'Start-Monitor.ps1')
