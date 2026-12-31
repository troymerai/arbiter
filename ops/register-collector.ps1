# 매일 수집을 Windows 작업 스케줄러에 등록한다. 다시 실행하면 덮어쓴다.
# 없애려면: Unregister-ScheduledTask -TaskName 'ARBITER daily collect'
$script = Join-Path $PSScriptRoot 'collect-daily.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At 18:00
# PC가 꺼져 있었으면 켜진 뒤에 돌고, 두 번 겹쳐 돌지 않는다
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'ARBITER daily collect' -Action $action -Trigger $trigger -Settings $settings -Description 'ARBITER: 평일 18시 시세 수집' -Force | Select-Object TaskName, State
Get-ScheduledTaskInfo -TaskName 'ARBITER daily collect' | Select-Object NextRunTime
