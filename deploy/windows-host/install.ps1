# Run in Windows PowerShell 5.1 as Administrator on each member's physical PC.
# No passwords or API keys are passed on command lines or printed.
#Requires -RunAsAdministrator
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$ConfigPath,
      [Parameter(Mandatory=$true)][string]$LibreHardwareMonitorPath)
$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitProcess) { throw 'Use 64-bit Windows PowerShell as Administrator.' }
$exe = (Resolve-Path -LiteralPath $LibreHardwareMonitorPath).Path
if ((Split-Path -Leaf $exe) -ne 'LibreHardwareMonitor.exe') { throw 'Select LibreHardwareMonitor.exe from the official extracted release.' }
if (-not $exe.StartsWith(([Environment]::GetFolderPath('ProgramFiles') + '\'),[StringComparison]::OrdinalIgnoreCase)) { throw 'Extract the official release under Program Files before installing an elevated startup task.' }
$agentSource = Join-Path $PSScriptRoot 'agent.ps1'
. $agentSource -ConfigPath $ConfigPath
$source = (Resolve-Path -LiteralPath $ConfigPath).Path
$config = Read-HostConfig -Path $source
$library = Join-Path (Split-Path -Parent $exe) 'LibreHardwareMonitorLib.dll'
if (-not (Test-Path -LiteralPath $library -PathType Leaf)) { throw 'Keep the complete official release folder, including LibreHardwareMonitorLib.dll.' }
$target = Join-Path $env:ProgramData 'CareerHubHost'
if (Test-Path -LiteralPath $target) {
    if ((Get-Item -LiteralPath $target).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Install directory must not be a link.' }
}
$null = New-Item -ItemType Directory -Path $target -Force
# Code and credentials may only be changed/read by local Administrators and SYSTEM.
$acl = New-Object Security.AccessControl.DirectorySecurity
$acl.SetAccessRuleProtection($true,$false)
$acl.SetOwner([Security.Principal.SecurityIdentifier]'S-1-5-32-544')
foreach ($sid in @('S-1-5-18','S-1-5-32-544')) {
    $rule = New-Object Security.AccessControl.FileSystemAccessRule(
        ([Security.Principal.SecurityIdentifier]$sid), 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $null = $acl.AddAccessRule($rule)
}
Set-Acl -LiteralPath $target -AclObject $acl
$agentTarget = Join-Path $target 'agent.ps1'
$configTarget = Join-Path $target 'host.json'
Stop-ScheduledTask -TaskName 'CareerHub-Windows-Host' -ErrorAction SilentlyContinue
# Validate and protect existing files before writing or launching SYSTEM tasks.
foreach ($name in @('agent.ps1','host.json','agent.log','agent.log.previous')) {
    $path = Join-Path $target $name
    if (Test-Path -LiteralPath $path) {
        $item = Get-Item -LiteralPath $path
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Agent files must not be directories or links.' }
        $fileAcl = New-Object Security.AccessControl.FileSecurity
        $fileAcl.SetAccessRuleProtection($true,$false)
        $fileAcl.SetOwner([Security.Principal.SecurityIdentifier]'S-1-5-32-544')
        foreach ($sid in @('S-1-5-18','S-1-5-32-544')) {
            $null = $fileAcl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule(
                ([Security.Principal.SecurityIdentifier]$sid), 'FullControl', 'Allow')))
        }
        Set-Acl -LiteralPath $path -AclObject $fileAcl
    }
}
Copy-Item -LiteralPath $agentSource -Destination $agentTarget -Force
@{host_id=$config.host_id; token=$config.token; hub_url=$config.hub_url; interval=15; library_path=$library} | ConvertTo-Json | Set-Content -LiteralPath $configTarget -Encoding UTF8
$shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$action = New-ScheduledTaskAction -Execute $shell -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $agentTarget + '" -ConfigPath "' + $configTarget + '"')
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$null = Register-ScheduledTask -TaskName 'CareerHub-Windows-Host' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force
Start-ScheduledTask -TaskName 'CareerHub-Windows-Host'
Write-Output 'Installed CareerHub-Windows-Host (startup). CPU sensors are read from LibreHardwareMonitorLib directly; GUI login is not required.'
Write-Output 'Wait 30-60 seconds; inspect the CPU physical Windows section in /admin/monitoring.'
Write-Output ('Local status log: ' + (Join-Path $target 'agent.log'))
