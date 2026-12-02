$ErrorActionPreference='Stop'
$who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$action=New-ScheduledTaskAction -Execute 'E:\AndroidLab\Xiaobudian\Runner\1.3.0\runtime\pythonw.exe' -Argument '-B "E:\AndroidLab\Xiaobudian\Runner\1.3.0\app\bridge_server.py" --root "E:\AndroidLab\Xiaobudian" --data "E:\AndroidLab\Xiaobudian\Runner\data" --port 38261' -WorkingDirectory 'E:\AndroidLab\Xiaobudian\Runner\1.3.0\app'
$trigger=New-ScheduledTaskTrigger -AtLogOn -User $who
$principal=New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
$settings=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'XbudRunnerBridge' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description '校园跑助手本机后台；不自动创建运动记录。' -Force | Out-Null
