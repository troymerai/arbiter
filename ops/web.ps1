# 웹을 켜거나(run) 시험한다(test). 웹에는 .env 가운데 DB 비밀번호만 넘긴다.
param([ValidateSet('run', 'test')][string]$Mode = 'run')
$repo = Split-Path $PSScriptRoot -Parent
& "$PSScriptRoot\pg-start.ps1"
$line = Get-Content "$repo\.env" -Encoding UTF8 | Where-Object { $_ -like 'POSTGRES_PASSWORD=*' }
$env:POSTGRES_PASSWORD = ($line -split '=', 2)[1].Trim()
$env:JAVA_HOME = (Get-ChildItem 'D:\arbiter-data\tools\jdk-25' -Directory | Select-Object -First 1).FullName
Set-Location "$repo\web"
if ($Mode -eq 'test') { & .\mvnw.cmd -q -B test } else { & .\mvnw.cmd -q -B spring-boot:run }
exit $LASTEXITCODE
