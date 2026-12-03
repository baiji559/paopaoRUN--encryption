[CmdletBinding()]
param(
    [ValidateSet('Preview','Status','Calibrate','ShortTest','Follow')][string]$Mode='Preview',
    [ValidateRange(1,3000)][double]$MaxMeters=1200,
    [ValidateRange(1,1800)][double]$MaxSeconds=900
)
$ErrorActionPreference='Stop'
$taskRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$env:TEMP=Join-Path $taskRoot 'temp';$env:TMP=$env:TEMP
$env:PYTHONIOENCODING='utf-8';$env:PYTHONDONTWRITEBYTECODE='1'
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
$candidates=@(
    (Join-Path $taskRoot 'toolchain\python\python.exe'),
    'C:\Program Files\WindowsApps\OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt\dependencies\python\python.exe'
)
$python=$candidates | Where-Object {Test-Path -LiteralPath $_} | Select-Object -First 1
if (!$python) { throw 'Python runtime unavailable. Use the bundled Codex Python or place Python with Pillow/NumPy in E:\AndroidLab\Xiaobudian\toolchain\python.' }
$controller=Join-Path $PSScriptRoot 'campus_controller.py'
switch ($Mode) {
    'Preview' { $arguments=@('plan') }
    'Status' { $arguments=@('status') }
    'Calibrate' { $arguments=@('calibrate','--apply') }
    'ShortTest' { $arguments=@('follow','--apply','--preparation-test','--max-seconds','12','--max-meters','20','--cadence','0') }
    'Follow' { $arguments=@('follow','--apply','--max-meters',$MaxMeters.ToString([Globalization.CultureInfo]::InvariantCulture),'--max-seconds',$MaxSeconds.ToString([Globalization.CultureInfo]::InvariantCulture)) }
}
& $python -B $controller @arguments
if ($LASTEXITCODE -ne 0) { throw "Controller stopped, exit code $LASTEXITCODE. See the message above. An active app run still needs to be paused in the app." }
if ($Mode -eq 'Preview') { Write-Output (Join-Path $PSScriptRoot 'validation\路线预览.html') }
