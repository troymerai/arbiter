# 집 PC의 DB를 통째로 떠 두고 14일이 지난 것은 지운다. 날마다 돌리려면 register-backup.ps1을 한 번 실행한다.
# 되살리기: pg_restore -h 127.0.0.1 -U postgres -d <빈 DB> <파일>
param([string]$Database = 'arbiter', [string]$Folder = 'D:\arbiter-data\backups', [int]$KeepDays = 14)
$bin = 'D:\arbiter-data\tools\pgsql-18\pgsql\bin'
$repo = Split-Path $PSScriptRoot -Parent
& "$PSScriptRoot\pg-start.ps1" | Out-Null
$line = Get-Content "$repo\.env" -Encoding UTF8 | Where-Object { $_ -like 'POSTGRES_PASSWORD=*' }
$env:PGPASSWORD = ($line -split '=', 2)[1].Trim()
$env:PGCLIENTENCODING = 'UTF8'
New-Item -ItemType Directory -Force $Folder | Out-Null
$file = Join-Path $Folder "$Database-$(Get-Date -Format yyyyMMdd-HHmm).dump"
$ok = $true
& "$bin\pg_dump.exe" -h 127.0.0.1 -U postgres -d $Database -Fc -f "$file.part"
if ($LASTEXITCODE -eq 0) { & "$bin\pg_restore.exe" -l "$file.part" | Out-Null }
if ($LASTEXITCODE -eq 0) {
    Move-Item "$file.part" $file -Force
    Get-ChildItem $Folder -Filter "$Database-*.dump" | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$KeepDays) } | Remove-Item
    $note = "$(Split-Path $file -Leaf), $([math]::Round((Get-Item $file).Length / 1MB, 1))MB"
} else {
    if (Test-Path "$file.part") { Remove-Item "$file.part" }
    $ok = $false; $note = 'backup failed'
}
Write-Output $note
$sql = "INSERT INTO beats (name, ok, note) VALUES ('backup', $("$ok".ToLower()), '$note') ON CONFLICT (name) DO UPDATE SET at = now(), ok = excluded.ok, note = excluded.note"
& "$bin\psql.exe" -h 127.0.0.1 -U arbiter_owner -d $Database -q -c $sql
if (-not $ok) { exit 1 }
