# 매주 탐색을 Windows 작업 스케줄러에 등록한다. 다시 실행하면 덮어쓴다. 백업(03:30)이 끝난 뒤에 돈다.
# 없애려면: Unregister-ScheduledTask -TaskName 'ARBITER weekly explore'
$script = Join-Path $PSScriptRoot 'explore-weekly.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Saturday -At 04:30
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'ARBITER weekly explore' -Action $action -Trigger $trigger -Settings $settings -Description 'ARBITER: 토요일 04:30 규칙 탐색' -Force | Select-Object TaskName, State
Get-ScheduledTaskInfo -TaskName 'ARBITER weekly explore' | Select-Object NextRunTime
