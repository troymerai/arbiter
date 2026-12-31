# PostgreSQL이 꺼져 있으면 켠다. 켜져 있으면 아무것도 하지 않는다.
$bin = 'D:\arbiter-data\tools\pgsql-18\pgsql\bin'
$data = 'D:\arbiter-data\pg\data'
& "$bin\pg_isready.exe" -h 127.0.0.1 -p 5432 -q
if ($LASTEXITCODE -eq 0) { Write-Output 'PostgreSQL이 이미 켜져 있습니다'; exit 0 }
Start-Process -FilePath "$bin\pg_ctl.exe" -ArgumentList "-D `"$data`" -l `"D:\arbiter-data\logs\postgres.log`" start" -WindowStyle Hidden
foreach ($i in 1..30) {
    Start-Sleep -Milliseconds 500
    & "$bin\pg_isready.exe" -h 127.0.0.1 -p 5432 -q
    if ($LASTEXITCODE -eq 0) { Write-Output 'PostgreSQL을 켰습니다'; exit 0 }
}
Write-Error 'PostgreSQL이 15초 안에 켜지지 않았습니다. D:\arbiter-data\logs\postgres.log를 보세요'; exit 1
