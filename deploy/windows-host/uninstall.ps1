#Requires -RunAsAdministrator
[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
foreach ($name in @('CareerHub-Windows-Host')) {
    Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
    }
}
Write-Output 'Removed CareerHub startup tasks. Private config and logs remain in ProgramData\CareerHubHost.'
Write-Output 'Disable this host registration on VM1 to revoke its key.'
