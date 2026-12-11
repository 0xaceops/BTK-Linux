# Fixture-only checks: no hardware queries, network, task registration or real keys.
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
foreach ($name in @('agent','install','uninstall')) {
    $tokens=$null; $errors=$null
    $null=[Management.Automation.Language.Parser]::ParseFile((Join-Path $root "deploy\windows-host\$name.ps1"),[ref]$tokens,[ref]$errors)
    if ($errors.Count) { throw ('PowerShell syntax error in '+$name) }
}
. (Join-Path $root 'deploy\windows-host\agent.ps1')
function Assert-True { param($Condition,[string]$Message) if (-not $Condition) { throw $Message } }
$rows=@(
    [pscustomobject]@{SensorType='Temperature';Identifier='/intelcpu/0/temperature/0';Name='CPU Package';Value=64.25},
    [pscustomobject]@{SensorType='Temperature';Identifier='/intelcpu/0/temperature/0';Name='Duplicate';Value=64},
    [pscustomobject]@{SensorType='Temperature';Identifier='/amdcpu/0/temperature/1';Name='CPU Core';Value=65},
    [pscustomobject]@{SensorType='Temperature';Identifier='/nvme/0/temperature/0';Name='SSD';Value=40},
    [pscustomobject]@{SensorType='Temperature';Identifier='/nvidiagpu/0/temperature/0';Name='GPU';Value=55},
    [pscustomobject]@{SensorType='Load';Identifier='/intelcpu/0/load/0';Name='Load';Value=23},
    [pscustomobject]@{SensorType='Temperature';Identifier='/intelcpu/0/temperature/5';Name='Missing';Value=$null},
    [pscustomobject]@{SensorType='Temperature';Identifier='/intelcpu/0/temperature/6';Name='NaN';Value=[double]::NaN}
)
$result=Convert-CpuSensors -Rows $rows
Assert-True ($result.status -eq 'ok' -and $result.sensors.Count -eq 2) 'CPU-only selection/dedup failed'
Assert-True ($result.sensors[1].celsius -eq 65) 'AMD sensor missing'
Assert-True ((Convert-CpuSensors -Rows @()).status -eq 'no_cpu_sensor') 'Empty sensors must not invent temperature'
function Read-LocalCpuSensors { param($LibraryPath) if (-not $script:provider) { throw 'Fixture library unavailable' }; return $script:rows }
$script:provider=$false
Assert-True ((Get-CpuTemperature).status -eq 'provider_unavailable') 'Missing provider must clear samples'
$script:provider=$true
Assert-True ((Get-CpuTemperature).status -eq 'ok') 'Mock provider CPU data missing'
$sample=Get-HostSample
Assert-True ($sample.scope -eq 'physical_host' -and $sample.platform -eq 'Windows' -and $sample.source -eq 'LibreHardwareMonitor/Library') 'Wrong measurement scope/source'
Assert-True (($sample|ConvertTo-Json -Depth 6) -notmatch 'token') 'Sample should not contain credentials'
function Invoke-WebRequest {
    param($Uri,$Method,$Headers,$Body,$ContentType,[switch]$UseBasicParsing,$MaximumRedirection,$TimeoutSec,$ErrorAction)
    Assert-True ($Uri -eq 'http://100.104.195.97:8888/api/system/windows-hosts/pc-test/temperature') 'Wrong endpoint'
    Assert-True ($MaximumRedirection -eq 0 -and $TimeoutSec -eq 10) 'Unsafe/unbounded HTTP options'
    Assert-True ($Headers['X-Host-Key'] -eq ('fixture-only-key-'+('x'*40))) 'Missing host credential'
    Assert-True (([Text.Encoding]::UTF8.GetString($Body)|ConvertFrom-Json).sensors.Count -eq 2) 'Invalid JSON transport'
    return [pscustomobject]@{StatusCode=202}
}
$config=[pscustomobject]@{host_id='pc-test';token=('fixture-only-key-'+('x'*40));hub_url='http://100.104.195.97:8888'}
Assert-True ((Send-HostSample -Config $config -Sample $sample) -eq 202) 'Delivery failed'
# Validate real PS5/.NET overloads used by config validation and the installer.
function Get-Content { param($LiteralPath,[switch]$Raw,$ErrorAction) return $script:fixtureConfig }
$script:fixtureConfig=$config|ConvertTo-Json
Assert-True ((Read-HostConfig -Path 'fixture-only.json').host_id -eq 'pc-test') 'Valid private hub rejected'
foreach ($hub in @('http://public.example.com','http://169.254.169.254','https://user:secret@example.com','https://example.com/api/')) {
    $config.hub_url=$hub; $script:fixtureConfig=$config|ConvertTo-Json
    $rejected=$false
    try { $null=Read-HostConfig -Path 'fixture-only.json' } catch { $rejected=$true }
    Assert-True $rejected 'Unsafe hub accepted'
}
$acl=New-Object Security.AccessControl.DirectorySecurity
$acl.SetAccessRuleProtection($true,$false)
$acl.SetOwner([Security.Principal.SecurityIdentifier]'S-1-5-32-544')
$rule=New-Object Security.AccessControl.FileSystemAccessRule(
    ([Security.Principal.SecurityIdentifier]'S-1-5-18'),'FullControl','ContainerInherit,ObjectInherit','None','Allow')
$null=$acl.AddAccessRule($rule)
$fileRule=New-Object Security.AccessControl.FileSystemAccessRule(
    ([Security.Principal.SecurityIdentifier]'S-1-5-18'),'FullControl','Allow')
Assert-True ($fileRule.AccessControlType -eq 'Allow') 'Installer ACL constructor mismatch'
Write-Output 'Windows PowerShell CPU-only sensor, missing-provider and HTTP transport checks passed.'
