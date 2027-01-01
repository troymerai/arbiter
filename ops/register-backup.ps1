# 매일 백업을 Windows 작업 스케줄러에 등록한다. 다시 실행하면 덮어쓴다.
# 없애려면: Unregister-ScheduledTask -TaskName 'ARBITER daily backup'
$script = Join-Path $PSScriptRoot 'backup.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Daily -At 03:30
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'ARBITER daily backup' -Action $action -Trigger $trigger -Settings $settings -Description 'ARBITER: 매일 03:30 DB 백업' -Force | Select-Object TaskName, State
