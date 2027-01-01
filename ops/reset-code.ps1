# 비밀번호를 잊었을 때 쓸 일회용 코드를 이 PC에서 만든다. 이메일을 적지 않으면 운영자 계정의 코드를 만든다.
# 다른 회원의 코드는 웹의 '비밀번호 코드 만들기'에서도 만들 수 있다.
param([string]$Email = '', [string]$Database = 'arbiter')
$bin = 'D:\arbiter-data\tools\pgsql-18\pgsql\bin'
$repo = Split-Path $PSScriptRoot -Parent
& "$PSScriptRoot\pg-start.ps1" | Out-Null
$line = Get-Content "$repo\.env" -Encoding UTF8 | Where-Object { $_ -like 'POSTGRES_PASSWORD=*' }
$env:PGPASSWORD = ($line -split '=', 2)[1].Trim()
$env:PGCLIENTENCODING = 'UTF8'
$bytes = New-Object byte[] 15
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$code = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
$hash = -join ([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($code)) | ForEach-Object { $_.ToString('x2') })
# 코드는 DB에도 해시만 남긴다. 앞서 만든 코드는 쓸 수 없게 한다. 시간(30분)은 웹의 Passwords.MINUTES와 같다
$made = @'
WITH who AS (
    SELECT id FROM members
    WHERE email NOT LIKE '%@arbiter.invalid' AND CASE WHEN :'mail' = '' THEN operator ELSE email = lower(trim(:'mail')) END
    ORDER BY id LIMIT 1
), closed AS (
    UPDATE resets SET expires_at = now() WHERE member_id IN (SELECT id FROM who) AND used_at IS NULL AND expires_at > now()
)
INSERT INTO resets (code_hash, member_id, expires_at) SELECT :'hash', id, now() + interval '30 minutes' FROM who RETURNING 'ok';
'@ | & "$bin\psql.exe" -h 127.0.0.1 -U arbiter_owner -d $Database -v ON_ERROR_STOP=1 -v "mail=$Email" -v "hash=$hash" -q -At
if ($LASTEXITCODE -ne 0) { Write-Error '코드를 만들지 못했습니다. 웹을 새로 켠 적이 없으면 ops\start.ps1을 먼저 실행하세요'; exit 1 }
if ($made -ne 'ok') { Write-Error '가입한 이메일이 아닙니다'; exit 1 }
Write-Output "일회용 코드 (30분 동안, 한 번만 쓸 수 있음): $code"
Write-Output '웹의 로그인 화면에서 "비밀번호를 잊었어요"를 누르고 이 코드를 적으세요: http://127.0.0.1:8710/reset'
