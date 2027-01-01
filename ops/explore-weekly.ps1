# 토요일 04:30에 작업 스케줄러가 켠다. 탐색 에이전트가 규칙을 config/explore.yaml의 ideas_per_run만큼 시도한다.
# 맡긴 검증이 있으면 먼저 비켜 주고, 이번 분기의 후보가 다 찼으면 바로 끝난다. 3시간이 지나면 멈춘다.
$repo = Split-Path $PSScriptRoot -Parent
$log = "D:\arbiter-data\logs\explore-$(Get-Date -Format yyyyMM).log"
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
& "$PSScriptRoot\pg-start.ps1" | Out-Null
Set-Location "$repo\worker"
"--- $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" | Out-File $log -Append -Encoding utf8
& "$env:USERPROFILE\.local\bin\uv.exe" run --no-sync arbiter-verify explore --hours 3 | Out-File $log -Append -Encoding utf8
exit $LASTEXITCODE
