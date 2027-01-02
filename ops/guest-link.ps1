# 한 사람에게만 주는 링크를 밖으로 열고(open), 닫고(close), 상태를 본다(status).
# open은 링크가 없으면 2주짜리를 만들어 열고, 있으면 그 링크를 다시 연다. -Days를 적으면 지금부터 그만큼으로 기간을 바꾼다.
# new는 다른 사람에게 줄 링크를 새로 만들어 연다. 앞의 링크는 그때부터 쓸 수 없다.
# 밖에서 오는 길은 Tailscale Funnel이 내고, 웹의 8720번 문에만 닿는다. 로그인 화면이 있는 8710번은 밖에서 보이지 않는다.
# 밖의 포트는 8443번이다. 443번은 이 PC의 Tracer 체험판이 쓴다. Funnel은 443, 8443, 10000번만 열 수 있다.
param([ValidateSet('open', 'new', 'close', 'status')][string]$Do = 'status', [ValidateRange(1, 60)][int]$Days = 14,
      [ValidateRange(1, 100)][int]$Daily = 10, [string]$Database = 'arbiter', [int]$Port = 8720, [ValidateSet(443, 8443, 10000)][int]$Outside = 8443,
      [string]$Note = 'D:\arbiter-data\guest-link.txt')
$repo = Split-Path $PSScriptRoot -Parent
$target = "http://127.0.0.1:$Port"
$tailscale = (Get-Command tailscale -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $tailscale) { $tailscale = 'C:\Program Files\Tailscale\tailscale.exe' }
$env:PGCLIENTENCODING = 'UTF8'
$env:PGPASSWORD = ((Get-Content "$repo\.env" -Encoding UTF8 | Where-Object { $_ -like 'POSTGRES_PASSWORD=*' }) -split '=', 2)[1].Trim()

function Invoke-Sql($sql, $vars = @{}) {
    $given = $vars.GetEnumerator() | ForEach-Object { '-v'; "$($_.Key)=$($_.Value)" }
    $out = $sql | & 'D:\arbiter-data\tools\pgsql-18\pgsql\bin\psql.exe' -h 127.0.0.1 -U arbiter_owner -d $Database -v ON_ERROR_STOP=1 @given -q -At
    if ($LASTEXITCODE -ne 0) { throw 'DB가 답하지 않았습니다. 웹을 새로 켠 적이 없으면 ops\start.ps1을 먼저 실행하세요' }
    $out
}
function Get-Hash($text) { -join ([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($text)) | ForEach-Object { $_.ToString('x2') }) }
function New-Token {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}
function Get-Token { if (Test-Path $Note) { ((Get-Content $Note -Encoding UTF8 -TotalCount 1) -split '/g/')[-1].Trim() } }
function Get-Page($address) { try { (Invoke-WebRequest $address -UseBasicParsing -TimeoutSec 10).StatusCode } catch { 0 } }
# 지금 이 컴퓨터의 $Outside번이 밖으로 이어 주는 곳. 없으면 비어 있다
function Get-Road {
    $set = (& $tailscale serve status --json | Out-String) | ConvertFrom-Json
    $web = $set.Web.PSObject.Properties | Where-Object { $_.Name -like "*:$Outside" } | Select-Object -First 1
    if ($web) { [pscustomobject]@{ To = @($web.Value.Handlers.PSObject.Properties.Value.Proxy); Public = [bool]$set.AllowFunnel.($web.Name) } }
}
function Close-Road {
    $road = Get-Road
    if ($road -and $road.To -contains $target) { & $tailscale funnel --https=$Outside off | Out-Null }
    $road = Get-Road
    -not ($road -and $road.To -contains $target)
}

& "$PSScriptRoot\pg-start.ps1" | Out-Null
function Format-Time($text) { if ($text) { ([datetime]$text).ToString('M월 d일 HH:mm') } }
function Get-Link {   # 명령 창의 글자판에 따라 한글이 깨질 수 있어서, DB와는 영문과 숫자만 주고받는다
    $row = Invoke-Sql @'
SELECT member_id, token_hash, until > now(), open, daily, to_char(until AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD HH24:MI'),
       to_char(first_at AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD HH24:MI'), to_char(last_at AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD HH24:MI'),
       (SELECT count(*) FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id WHERE s.owner_id = member_id)
FROM guest_links ORDER BY made_at DESC LIMIT 1;
'@
    if ($row) {
        $v = $row -split '\|'
        [pscustomobject]@{ Member = $v[0]; Hash = $v[1]; Alive = $v[2] -eq 't'; Open = $v[3] -eq 't'; Daily = $v[4]; Until = Format-Time $v[5]
                           First = Format-Time $v[6]; Last = Format-Time $v[7]; Jobs = $v[8] }
    }
}

if ($Do -eq 'close') {
    $shut = Close-Road
    Invoke-Sql 'UPDATE guest_links SET open = false WHERE open;'
    if (-not $shut) { Write-Error "밖으로 이어진 길을 닫지 못했습니다. 화면은 웹이 막고 있습니다. 직접 닫으려면: & '$tailscale' funnel --https=$Outside off"; exit 1 }
    Write-Output '닫았습니다. 링크를 눌러도 열리지 않습니다. 기간이 남아 있으면 open으로 같은 링크를 다시 열 수 있습니다'
    exit 0
}

if ($Do -eq 'status') {
    $now = Get-Link
    if (-not $now) { Write-Output '아직 만든 링크가 없습니다'; exit 0 }
    $road = Get-Road
    $out = $road -and $road.Public -and $road.To -contains $target
    $token = Get-Token
    if ($token -and (Get-Hash $token) -eq $now.Hash) { Write-Output "링크: $(Get-Content $Note -Encoding UTF8 -TotalCount 1)" }
    Write-Output "상태: $(if (-not $now.Alive) { '기간이 끝남' } elseif ($now.Open -and $out) { '열려 있음' } else { '닫혀 있음' }), $($now.Until)까지, 하루 $($now.Daily)번"
    if ($out -and -not ($now.Alive -and $now.Open)) { Write-Output '밖으로 이어진 길이 아직 남아 있습니다. close로 닫으세요' }
    Write-Output "들어온 때: $(if ($now.First) { "처음 $($now.First), 마지막 $($now.Last)" } else { '아직 없음' }), 맡긴 검증 $($now.Jobs)건"
    exit 0
}

# ---- 여기부터 open과 new
if ((Get-Page "$target/app.css") -ne 200) { Write-Error '웹이 꺼져 있거나 옛 판입니다. ops\start.ps1을 먼저 실행하세요'; exit 1 }
$me = (& $tailscale status --json | Out-String) | ConvertFrom-Json
if ($me.BackendState -ne 'Running') { Write-Error 'Tailscale이 꺼져 있거나 로그인돼 있지 않습니다'; exit 1 }
$name = $me.Self.DNSName.TrimEnd('.')
$road = Get-Road
if ($road -and $road.To -notcontains $target) { Write-Error "Tailscale의 ${Outside}번을 다른 일에 쓰고 있어서 덮어쓰지 않았습니다. tailscale serve status로 확인하세요"; exit 1 }

$now = Get-Link
$token = Get-Token
if ($Do -eq 'new' -or -not $now) {
    $token = New-Token
    Invoke-Sql @'
BEGIN;
UPDATE guest_links SET open = false, until = least(until, now());
WITH one AS (INSERT INTO members (email, password_hash, display_name)
             VALUES ('guest-' || gen_random_uuid() || '@arbiter.invalid', '{bcrypt}!', U&'\C190\B2D8') RETURNING id)
INSERT INTO guest_links (member_id, token_hash, until, daily) SELECT id, :'hash', now() + make_interval(days => :days), :daily FROM one;
COMMIT;
'@ @{ hash = Get-Hash $token; days = $Days; daily = $Daily }
} else {
    if ($PSBoundParameters.ContainsKey('Days')) {
        Invoke-Sql 'UPDATE guest_links SET until = now() + make_interval(days => :days), told_end = false WHERE member_id = :one;' @{ days = $Days; one = $now.Member }
    } elseif (-not $now.Alive) {
        Write-Error '기간이 끝난 링크입니다. 같은 사람에게 더 열려면 open -Days 14, 다른 사람에게 주려면 new를 쓰세요'; exit 1
    }
    if ($PSBoundParameters.ContainsKey('Daily')) { Invoke-Sql 'UPDATE guest_links SET daily = :daily WHERE member_id = :one;' @{ daily = $Daily; one = $now.Member } }
    if (-not $token -or (Get-Hash $token) -ne $now.Hash) {
        $token = New-Token
        Invoke-Sql 'UPDATE guest_links SET token_hash = :''hash'' WHERE member_id = :one;' @{ hash = Get-Hash $token; one = $now.Member }
        Write-Output "적어 둔 링크($Note)가 없어서 주소를 새로 만들었습니다. 전에 보낸 링크는 이제 쓸 수 없습니다"
    }
}
$address = "https://$name$(if ($Outside -ne 443) { ":$Outside" })/g/$token"
[IO.File]::WriteAllText($Note, "$address`r`n")   # DB에는 해시만 있어서, 다시 볼 수 있게 저장소 밖에 적어 둔다

$ok = $false
try {
    Invoke-Sql 'UPDATE guest_links SET open = (token_hash = :''hash'');' @{ hash = Get-Hash $token }
    if ((Get-Page "$target/g/$token") -ne 200) { Write-Error '링크를 만들었지만 웹이 열어 주지 않습니다'; exit 1 }
    Write-Output '밖으로 잇습니다. 처음이면 아래에 승인 주소가 나옵니다. 브라우저에서 승인하면 저절로 이어서 진행합니다'
    & $tailscale funnel --bg --yes --https=$Outside $target
    $road = Get-Road
    $ok = $road -and $road.Public -and $road.To -contains $target
} finally {
    if (-not $ok) {   # 승인하지 않고 멈춰도 여기로 온다
        [void](Close-Road)
        Invoke-Sql 'UPDATE guest_links SET open = false WHERE open;'
        Write-Output '밖으로 열지 않았습니다'
    }
}
if (-not $ok) { exit 1 }

# 이 PC에서 그냥 열면 집 안의 길로 가므로, 밖에서 쓰는 주소를 물어 그 길로 열어 본다
Write-Output '밖에서 열리는지 확인합니다. 처음에는 몇 분 걸립니다'
$seen = ''
foreach ($i in 1..36) {
    $ip = Resolve-DnsName $name -Type A -Server 1.1.1.1 -DnsOnly -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress } | Select-Object -First 1
    if ($ip) { $seen = & curl.exe -s -o NUL -m 20 -w '%{http_code}' --resolve "${name}:${Outside}:$($ip.IPAddress)" $address }
    if ($seen -eq '200') { break }
    Start-Sleep 5
}
$now = Get-Link
if ($seen -eq '200') { Write-Output '밖에서 열리는 것을 확인했습니다' }
else { Write-Output '아직 밖에서 열리는 것을 확인하지 못했습니다. 주소가 퍼지는 데 10분쯤 걸릴 수 있습니다. 휴대폰의 Wi-Fi를 끄고 눌러 보세요' }
Set-Clipboard $address
Write-Output "$($now.Until)까지, 하루 $($now.Daily)번 검증할 수 있습니다. 그동안 이 PC와 ops\start.ps1의 두 창을 켜 두세요"
Write-Output "링크(복사해 두었습니다): $address"
