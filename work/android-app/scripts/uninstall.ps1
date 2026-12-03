$ErrorActionPreference='Stop'
$dataRoot='E:\AndroidLab\Xiaobudian\Runner\data'
$config=Get-Content -LiteralPath (Join-Path $dataRoot 'connection.json') -Raw | ConvertFrom-Json
$headers=@{'X-Xbud-Token'=$config.token}
try {
    $null=Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:38261/stop' -Headers $headers -Body '{}' -ContentType 'application/json' -TimeoutSec 5
    for($i=0;$i -lt 30;$i++) {
        $state=Invoke-RestMethod -Uri 'http://127.0.0.1:38261/state' -Headers $headers -TimeoutSec 5
        if($state.phase -notin @('checking','preparing','running','finishing')){break}
        Start-Sleep -Seconds 1
    }
    if($state.phase -in @('preparing','running','finishing')){throw '请先在 MuMu 中暂停任务，再移除后台。'}
} catch [System.Net.WebException] {}
Unregister-ScheduledTask -TaskName 'XbudRunnerBridge' -Confirm:$false -ErrorAction SilentlyContinue
$pidFile=Join-Path $dataRoot 'bridge.pid'
if(Test-Path -LiteralPath $pidFile){
    $bridgePid=[int](Get-Content -LiteralPath $pidFile -Raw)
    $process=Get-CimInstance Win32_Process -Filter ('ProcessId='+$bridgePid)
    if($process.CommandLine -like '*E:\AndroidLab\Xiaobudian\Runner\*bridge_server.py*'){Stop-Process -Id $bridgePid}
}
Write-Output '后台已停止，登录启动已取消。可自行删除 E:\AndroidLab\Xiaobudian\Runner；MuMu 和小步点数据会保留。'
