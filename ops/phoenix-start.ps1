# 실행 추적 화면(Arize Phoenix)을 켠다. 이 PC에서만 열린다: http://127.0.0.1:6006
# 켜져 있을 때 돌린 검증만 화면에 남는다. 꺼져 있어도 검증은 똑같이 되고, 원문은 traces 폴더에 남는다.
$env:PHOENIX_HOST = '127.0.0.1'
$env:PHOENIX_PORT = '6006'
$env:PHOENIX_WORKING_DIR = 'D:\arbiter-data\phoenix'
$env:PHOENIX_TELEMETRY_ENABLED = 'false'
$env:PYTHONUTF8 = '1'
New-Item -ItemType Directory -Force $env:PHOENIX_WORKING_DIR | Out-Null
& 'D:\arbiter-data\tools\phoenix\Scripts\phoenix.exe' serve
