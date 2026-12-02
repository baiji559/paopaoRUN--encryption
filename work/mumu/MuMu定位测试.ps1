[CmdletBinding(DefaultParameterSetName = 'Route')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Route')]
    [string]$RouteFile,
    [Parameter(Mandatory, ParameterSetName = 'Point')]
    [ValidateRange(-180, 180)][double]$Longitude,
    [Parameter(Mandatory, ParameterSetName = 'Point')]
    [ValidateRange(-90, 90)][double]$Latitude,
    [ValidateRange(0.1, 15)][double]$SpeedMetersPerSecond = 2.5,
    [ValidateRange(0.5, 10)][double]$IntervalSeconds = 2,
    [Parameter(ParameterSetName = 'Route')]
    [ValidateRange(0, 240)][int]$ShakeCadence = 0,
    [ValidateRange(0, 1000)][int]$VmIndex = 0,
    [ValidateSet('WGS84','GCJ02','BD09')][string]$CoordinateSystem = 'WGS84',
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'MuMu坐标转换.ps1')
$taskRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$cli = Join-Path $taskRoot 'MuMu\nx_main\mumu-cli.exe'
$culture = [Globalization.CultureInfo]::InvariantCulture
$env:TEMP = Join-Path $taskRoot 'temp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null

function Get-DistanceMeters($a, $b) {
    $r = [Math]::PI / 180
    $dLat = ($b.latitude - $a.latitude) * $r
    $dLon = ($b.longitude - $a.longitude) * $r
    $h = [Math]::Pow([Math]::Sin($dLat / 2), 2) +
        [Math]::Cos($a.latitude * $r) * [Math]::Cos($b.latitude * $r) *
        [Math]::Pow([Math]::Sin($dLon / 2), 2)
    return 6371008.8 * 2 * [Math]::Asin([Math]::Sqrt([Math]::Min(1.0, $h)))
}

function Send-Point([double]$lon, [double]$lat) {
    $target=Convert-Wgs84ToMuMuPoint $lon $lat
    $raw = & $cli control --vmindex $VmIndex tool location --longitude $target.longitude.ToString('F7', $culture) --latitude $target.latitude.ToString('F7', $culture)
    if ($LASTEXITCODE -ne 0) { throw "MuMu CLI failed: $raw" }
    $reply = ($raw -join "`n") | ConvertFrom-Json
    if ($null -eq $reply.errcode -or $reply.errcode -ne 0) { throw "MuMu rejected location: $raw" }
}

function Send-Shake {
    $raw = & $cli control --vmindex $VmIndex tool func --name shake
    if ($LASTEXITCODE -ne 0) { throw "MuMu shake command failed: $raw" }
    $reply = ($raw -join "`n") | ConvertFrom-Json
    if ($null -eq $reply.errcode -or $reply.errcode -ne 0) { throw "MuMu rejected shake: $raw" }
}

if ($PSCmdlet.ParameterSetName -eq 'Point') {
    $point=Convert-ToWgs84Point $Longitude $Latitude $CoordinateSystem
    if (!$Apply) {
        [pscustomobject]@{ mode='preview'; vm_index=$VmIndex; input_coordinate_system=$CoordinateSystem; input_longitude=$Longitude; input_latitude=$Latitude; target_wgs84=$point; mumu_bd09=(Convert-Wgs84ToMuMuPoint $point.longitude $point.latitude) } | ConvertTo-Json
        return
    }
    if (!(Test-Path -LiteralPath $cli)) { throw "MuMu CLI not found: $cli" }
    Send-Point $point.longitude $point.latitude
    Write-Output 'Fixed test point sent. No app buttons were pressed.'
    return
}

$rows = @(Import-Csv -LiteralPath $RouteFile -Encoding UTF8)
if ($rows.Count -lt 2) { throw 'CSV needs at least two points and longitude,latitude headers.' }
$points = @($rows | ForEach-Object {
    $lon = [double]::Parse($_.longitude, $culture)
    $lat = [double]::Parse($_.latitude, $culture)
    if ([double]::IsNaN($lon) -or [double]::IsNaN($lat) -or
        $lon -lt -180 -or $lon -gt 180 -or $lat -lt -90 -or $lat -gt 90) {
        throw 'CSV contains invalid coordinates.'
    }
    Convert-ToWgs84Point $lon $lat $CoordinateSystem
})
$cumulative = [Collections.Generic.List[double]]::new()
$cumulative.Add(0)
for ($i=1; $i -lt $points.Count; $i++) {
    $cumulative.Add($cumulative[$i-1] + (Get-DistanceMeters $points[$i-1] $points[$i]))
}
$length = $cumulative[$cumulative.Count-1]
if ($length -le 0) { throw 'Route length must be greater than zero.' }
$duration = $length / $SpeedMetersPerSecond
$summary = [ordered]@{
    mode = $(if ($Apply) { 'location-replay' } else { 'preview' })
    point_count = $points.Count
    input_coordinate_system = $CoordinateSystem
    mumu_command_coordinate_system = 'BD09'
    distance_meters = [Math]::Round($length, 2)
    duration_seconds = [Math]::Round($duration, 2)
    speed_meters_per_second = $SpeedMetersPerSecond
    starts_app_run = $false
    shake_cadence_per_minute = $ShakeCadence
    simulates_hardware_step_events = $false
    submits_results = $false
}
$summary | ConvertTo-Json | Write-Output
if (!$Apply) { return }
if (!(Test-Path -LiteralPath $cli)) { throw "MuMu CLI not found: $cli" }
$logPath = Join-Path $PSScriptRoot ('validation\location-replay-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.jsonl')
New-Item -ItemType Directory -Path (Split-Path -Parent $logPath) -Force | Out-Null
$clock = [Diagnostics.Stopwatch]::StartNew()
$segment = 0
$nextTick = 0.0
$nextShake = 0.0
$shakeInterval = $(if ($ShakeCadence -gt 0) { 60.0/$ShakeCadence } else { [double]::PositiveInfinity })
$shakeCount = 0
$positionCount = 0
while ($true) {
    $elapsed = $clock.Elapsed.TotalSeconds
    if ($elapsed -ge $nextTick -or $elapsed -ge $duration) {
        $distance = [Math]::Min($length, $elapsed * $SpeedMetersPerSecond)
        while ($segment -lt $points.Count-2 -and $cumulative[$segment+1] -le $distance) { $segment++ }
        $segmentLength = $cumulative[$segment+1] - $cumulative[$segment]
        $fraction = $(if ($segmentLength -gt 0) { ($distance-$cumulative[$segment])/$segmentLength } else { 1.0 })
        $a = $points[$segment]; $b = $points[$segment+1]
        $deltaLon = (($b.longitude-$a.longitude+540) % 360)-180
        $lon = (($a.longitude+$deltaLon*$fraction+540) % 360)-180
        $lat = $a.latitude + ($b.latitude-$a.latitude)*$fraction
        Send-Point $lon $lat
        $positionCount++
        [ordered]@{ event='location'; elapsed_seconds=[Math]::Round($clock.Elapsed.TotalSeconds, 3); longitude=$lon; latitude=$lat } |
            ConvertTo-Json -Compress | Add-Content -LiteralPath $logPath -Encoding UTF8
        if ($distance -ge $length) { break }
        $nextTick = [Math]::Min($duration, ([Math]::Floor($clock.Elapsed.TotalSeconds/$IntervalSeconds)+1)*$IntervalSeconds)
    }
    if ($ShakeCadence -gt 0 -and $clock.Elapsed.TotalSeconds -ge $nextShake -and $clock.Elapsed.TotalSeconds -lt $duration) {
        Send-Shake
        $shakeCount++
        [ordered]@{ event='shake'; elapsed_seconds=[Math]::Round($clock.Elapsed.TotalSeconds, 3); count=$shakeCount } |
            ConvertTo-Json -Compress | Add-Content -LiteralPath $logPath -Encoding UTF8
        # Skip elapsed slots instead of sending a burst after a slow command.
        $nextShake = ([Math]::Floor($clock.Elapsed.TotalSeconds/$shakeInterval)+1)*$shakeInterval
    }
    $nextWake = $(if ($ShakeCadence -gt 0) { [Math]::Min($nextTick,$nextShake) } else { $nextTick })
    $waitMs = [Math]::Max(0.0, ($nextWake-$clock.Elapsed.TotalSeconds)*1000)
    if ($waitMs -gt 0) { Start-Sleep -Milliseconds ([int]$waitMs) }
}
Write-Output "Location replay complete. Log: $logPath"
Write-Output "Accepted location updates: $positionCount; accepted shake commands: $shakeCount. Shake commands are not verified app steps."
