# PostgreSQL을 D:\arbiter-data\pg 에 처음 한 번 만든다. 관리자 권한이 필요 없고, 이 PC에서만 접속된다.
$ErrorActionPreference = 'Stop'
$bin = 'D:\arbiter-data\tools\pgsql-18\pgsql\bin'
$data = 'D:\arbiter-data\pg\data'
$repo = Split-Path $PSScriptRoot -Parent
$line = Get-Content "$repo\.env" -Encoding UTF8 | Where-Object { $_ -like 'POSTGRES_PASSWORD=*' }
$password = ($line -split '=', 2)[1].Trim()
if (-not $password) { throw '.env의 POSTGRES_PASSWORD가 비어 있습니다' }
if (Test-Path "$data\PG_VERSION") { Write-Output '이미 만들어져 있습니다'; exit 0 }
$pwfile = [IO.Path]::GetTempFileName()
try {
    [IO.File]::WriteAllText($pwfile, $password)
    & "$bin\initdb.exe" -D $data -U postgres -E UTF8 --locale=C --auth=scram-sha-256 "--pwfile=$pwfile" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "initdb 실패 $LASTEXITCODE" }
} finally { Remove-Item $pwfile -Force }
Add-Content "$data\postgresql.conf" -Encoding ascii -Value @"
listen_addresses = '127.0.0.1'
port = 5432
shared_buffers = 128MB
max_connections = 40
timezone = 'Asia/Seoul'
logging_collector = on
log_directory = 'log'
"@
& "$PSScriptRoot\pg-start.ps1"
$env:PGPASSWORD = $password
$quoted = $password.Replace("'", "''")
$sql = @"
CREATE ROLE arbiter_owner LOGIN PASSWORD '$quoted';
CREATE ROLE arbiter_web LOGIN PASSWORD '$quoted';
CREATE ROLE arbiter_worker LOGIN PASSWORD '$quoted';
CREATE DATABASE arbiter OWNER arbiter_owner;
CREATE DATABASE arbiter_test OWNER arbiter_owner;
"@
$sql | & "$bin\psql.exe" -h 127.0.0.1 -U postgres -d postgres -v ON_ERROR_STOP=1 -q
if ($LASTEXITCODE -ne 0) { throw 'DB 역할 만들기 실패' }
Write-Output 'PostgreSQL 준비 완료 (127.0.0.1:5432, DB arbiter와 arbiter_test)'
