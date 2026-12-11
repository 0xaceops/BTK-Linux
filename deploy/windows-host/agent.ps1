# Windows PowerShell 5.1, no Python dependency. Dot-source for diagnostics/tests.
[CmdletBinding()]
param([string]$ConfigPath = "$env:ProgramData\CareerHubHost\host.json", [switch]$Once, [switch]$DryRun)

function Convert-CpuSensors {
    param([object[]]$Rows)
    $readings = @(); $seen = @{}
    foreach ($row in $Rows) {
        if ($row.SensorType -ne 'Temperature' -or $null -eq $row.Value) { continue }
        $id = ([string]$row.Identifier).ToLowerInvariant()
        if ($id -cnotmatch '^/(intelcpu|amdcpu)/[0-9]+/temperature/[0-9]+$' -or $seen.ContainsKey($id)) { continue }
        if ($row.Value -is [string] -and [string]::IsNullOrWhiteSpace($row.Value)) { continue }
        try { $value = [double]$row.Value } catch { continue }
        if ([double]::IsNaN($value) -or [double]::IsInfinity($value) -or $value -lt -20 -or $value -gt 150) { continue }
        $name = [string]$row.Name
        if ([string]::IsNullOrWhiteSpace($name)) { $name = 'CPU' }
        if ($name.Length -gt 80) { $name = $name.Substring(0,80) }
        $seen[$id] = $true
        $readings += @{id=$id; name=$name; celsius=[math]::Round($value,1)}
        if ($readings.Count -ge 32) { break }
    }
    $status = if ($readings.Count -gt 0) { 'ok' } else { 'no_cpu_sensor' }
    return @{status=$status; sensors=@($readings)}
}

function Read-LocalCpuSensors {
    param([string]$LibraryPath)
    $resolved = (Resolve-Path -LiteralPath $LibraryPath -ErrorAction Stop).Path
    $programFiles = [Environment]::GetFolderPath('ProgramFiles') + '\'
    if (-not $resolved.StartsWith($programFiles,[StringComparison]::OrdinalIgnoreCase) -or
        (Split-Path -Leaf $resolved) -ne 'LibreHardwareMonitorLib.dll') { throw 'CPU library must be installed under Program Files.' }
    $null = [Reflection.Assembly]::LoadFrom($resolved)
    $computer = New-Object LibreHardwareMonitor.Hardware.Computer
    try {
        $computer.IsCpuEnabled = $true
        $computer.Open()
        foreach ($hardware in $computer.Hardware) {
            if ([string]$hardware.HardwareType -ne 'Cpu') { continue }
            $hardware.Update()
            foreach ($sensor in $hardware.Sensors) {
                # Materialize before Computer.Close; never report HDD/GPU temperatures.
                [pscustomobject]@{SensorType=[string]$sensor.SensorType; Identifier=[string]$sensor.Identifier;
                    Name=[string]$sensor.Name; Value=$sensor.Value}
            }
        }
    } finally { $computer.Close() }
}

function Get-CpuTemperature {
    param([string]$LibraryPath)
    try {
        $rows = @(Read-LocalCpuSensors -LibraryPath $LibraryPath)
        return Convert-CpuSensors -Rows $rows
    } catch {
        Write-Verbose ('CPU reader error type: ' + $_.Exception.GetBaseException().GetType().Name)
        return @{status='provider_unavailable'; sensors=@()}
    }
}

function Get-HostSample {
    param([string]$LibraryPath)
    $temperature = Get-CpuTemperature -LibraryPath $LibraryPath
    return @{platform='Windows'; scope='physical_host'; source='LibreHardwareMonitor/Library';
        sampled_at=[DateTimeOffset]::UtcNow.ToString('o'); status=$temperature.status; sensors=@($temperature.sensors)}
}

function Read-HostConfig {
    param([string]$Path)
    try { $config = Get-Content -LiteralPath $Path -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop }
    catch { throw 'Cannot read private host config. Check file path, JSON and permissions.' }
    if ($config.host_id -isnot [string] -or $config.host_id -cnotmatch '^[a-z0-9][a-z0-9_-]{0,31}$' -or
        $config.token -isnot [string] -or $config.token.Length -lt 32 -or $config.token.Length -gt 256 -or
        $config.token -cnotmatch '^[A-Za-z0-9_-]+$' -or $config.hub_url -isnot [string]) { throw 'Invalid private host config; credentials hidden.' }
    try { $uri = [uri]$config.hub_url } catch { throw 'Invalid hub URL.' }
    $private = $false; $address = $null
    if ([System.Net.IPAddress]::TryParse($uri.Host,[ref]$address) -and $address.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork) {
        $bytes = $address.GetAddressBytes()
        $private = $bytes[0] -eq 10 -or $bytes[0] -eq 127 -or
            ($bytes[0] -eq 172 -and $bytes[1] -ge 16 -and $bytes[1] -le 31) -or
            ($bytes[0] -eq 192 -and $bytes[1] -eq 168) -or
            ($bytes[0] -eq 100 -and $bytes[1] -ge 64 -and $bytes[1] -le 127)
    }
    if (-not $uri.IsAbsoluteUri -or -not $uri.Host -or $uri.UserInfo -or $uri.Query -or $uri.Fragment -or
        $uri.AbsolutePath -ne '/' -or -not ($uri.Scheme -eq 'https' -or ($uri.Scheme -eq 'http' -and $private))) {
        throw 'Hub must use HTTPS or a private/Tailscale IPv4; no embedded credentials/path.'
    }
    return $config
}

function Send-HostSample {
    param($Config, $Sample)
    $endpoint = $Config.hub_url.TrimEnd('/') + '/api/system/windows-hosts/' + $Config.host_id + '/temperature'
    $bytes = [Text.Encoding]::UTF8.GetBytes(($Sample | ConvertTo-Json -Depth 6 -Compress))
    try {
        $reply = Invoke-WebRequest -Uri $endpoint -Method Post -Headers @{'X-Host-Key'=$Config.token} -Body $bytes -ContentType 'application/json; charset=utf-8' -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 10 -ErrorAction Stop
        return [int]$reply.StatusCode
    } catch {
        # Never print exception URLs, request headers or full server responses.
        if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode }
        return 0
    }
}

function Write-HostStatus {
    param([string]$Path, [string]$Message)
    if (Test-Path -LiteralPath $Path) {
        if ((Get-Item -LiteralPath $Path).Length -gt 262144) {
            Move-Item -LiteralPath $Path -Destination ($Path + '.previous') -Force
        }
    }
    Add-Content -LiteralPath $Path -Value ([DateTimeOffset]::UtcNow.ToString('o') + ' ' + $Message) -Encoding UTF8
}

function Invoke-HostAgent {
    param([string]$Path, [switch]$Single, [switch]$Preview)
    if ($env:OS -ne 'Windows_NT') { throw 'Run this agent on the physical Windows host.' }
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $config = Read-HostConfig -Path $Path
    $interval = 15
    if ($null -ne $config.interval) {
        try { $interval = [math]::Min(300,[math]::Max(10,[int]$config.interval)) } catch { throw 'Invalid interval.' }
    }
    $log = Join-Path (Split-Path -Parent (Resolve-Path -LiteralPath $Path).Path) 'agent.log'
    while ($true) {
        $libraryPath = if ($config.library_path -is [string]) { $config.library_path } else { Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'LibreHardwareMonitor\LibreHardwareMonitorLib.dll' }
        $sample = Get-HostSample -LibraryPath $libraryPath
        if ($Preview) { $sample | ConvertTo-Json -Depth 6; return }
        $code = Send-HostSample -Config $config -Sample $sample
        $message = 'HTTP=' + $code + ' sensor_status=' + $sample.status
        Write-HostStatus -Path $log -Message $message
        if ($Single) {
            Write-Output $message
            if ($code -ne 202) { throw 'Host telemetry was not accepted. Check agent.log (HTTP status only).' }
            return
        }
        Start-Sleep -Seconds $interval
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    Invoke-HostAgent -Path $ConfigPath -Single:$Once -Preview:$DryRun
}
