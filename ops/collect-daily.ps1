# 평일 18시에 작업 스케줄러가 켠다. DB를 켜고 빠진 거래일을 채운다.
$repo = Split-Path $PSScriptRoot -Parent
$log = "D:\arbiter-data\logs\collect-$(Get-Date -Format yyyyMM).log"
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
& "$PSScriptRoot\pg-start.ps1" | Out-Null
Set-Location "$repo\worker"
"--- $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" | Out-File $log -Append -Encoding utf8
& "$env:USERPROFILE\.local\bin\uv.exe" run --no-sync arbiter-collect daily | Out-File $log -Append -Encoding utf8
exit $LASTEXITCODE
