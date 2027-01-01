# 웹과 검증 작업 프로그램을 창 두 개로 켜고, 웹이 열리면 브라우저로 보여 준다. 끄려면 두 창을 닫는다.
$repo = Split-Path $PSScriptRoot -Parent
$web = 'http://127.0.0.1:8710'
function Test-Web { try { (Invoke-WebRequest "$web/login" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { $false } }
function Open-Window($title, $command) {
    Start-Process powershell -ArgumentList '-NoExit', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', "`"`$Host.UI.RawUI.WindowTitle = '$title'; $command`""
}
if (Test-Web) { Write-Output '이미 켜져 있습니다'; Start-Process $web; exit 0 }
& "$PSScriptRoot\pg-start.ps1"
Open-Window 'ARBITER 웹' "& '$repo\ops\web.ps1'"
foreach ($i in 1..60) { if (Test-Web) { break }; Start-Sleep 2 }
if (-not (Test-Web)) { Write-Error '웹이 2분 안에 열리지 않았습니다. ARBITER 웹 창의 글을 보세요'; exit 1 }
Open-Window 'ARBITER 검증' "Set-Location '$repo\worker'; uv run --no-sync arbiter-verify work"
Start-Process $web
Write-Output "켰습니다. 주소는 $web, 처음이면 'ARBITER 웹' 창의 초대 코드로 가입하세요"
