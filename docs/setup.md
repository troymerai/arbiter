# 설치와 실행

Windows 11의 PowerShell 기준입니다.

## 준비할 것

- [공공데이터포털](https://www.data.go.kr)과 [한국은행 ECOS](https://ecos.bok.or.kr/api) 인증키 (무료)
- VRAM 16GB 이상의 NVIDIA 그래픽카드
- `D:\arbiter-data\tools`에 압축을 푼 PostgreSQL 18(`pgsql-18`), JDK 25(`jdk-25`), llama.cpp CUDA판(`llama.cpp`)
- `D:\arbiter-data\models`에 내려받은 [모델](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF)(약 37GB)과 [한국어 보정 파일](https://huggingface.co/LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA). 폴더와 파일 이름은 [agents.yaml](../config/agents.yaml)에 있습니다.

## 1. 내려받기

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
```

설치한 뒤에는 PowerShell을 새로 엽니다. Python은 uv가 알아서 준비합니다.

```powershell
git clone https://github.com/troymerai/arbiter.git
cd arbiter
cp .env.example .env
notepad .env
```

## 2. 설정

메모장에 열린 `.env`에서 아래 항목을 채우고 저장합니다. DB 비밀번호는 새로 정해 적습니다.

```ini
DATA_GO_KR_API_KEY=발급받은_공공데이터포털_인증키
ECOS_API_KEY=발급받은_한국은행_인증키
POSTGRES_PASSWORD=새로_정한_비밀번호
```

## 3. DB와 시세 준비

처음 한 번만 합니다.

```powershell
powershell -ExecutionPolicy Bypass -File ops\pg-init.ps1
cd worker
uv sync
uv run arbiter-collect backfill
uv run arbiter-market build
cd ..
```

## 4. 실행

```powershell
powershell -ExecutionPolicy Bypass -File ops\start.ps1
```

웹과 검증 작업 프로그램이 각각 `ARBITER 웹`, `ARBITER 검증` 창으로 켜지고 브라우저에 `http://127.0.0.1:8710`이 열립니다. 처음이면 `ARBITER 웹` 창에 나온 초대 코드로 가입합니다.

비밀번호를 잊으면 아래 명령으로 일회용 코드를 만들어 로그인 화면의 '비밀번호를 잊었어요'에 적습니다. 다른 회원의 코드는 웹의 더 보기 메뉴에서도 만들 수 있습니다.

```powershell
powershell -ExecutionPolicy Bypass -File ops\reset-code.ps1
```

종료하려면 두 창을 닫습니다. PC를 다시 켠 뒤나 코드를 바꾼 뒤에는 4번만 다시 하면 됩니다. 켜져 있던 창은 닫고 새로 켭니다.

## 재무와 수급 전략까지 쓰기

`.env`에 [OpenDART](https://opendart.fss.or.kr) 인증키와 [한국투자증권 오픈API](https://apiportal.koreainvestment.com) 키를 더 넣고 `worker` 폴더에서 실행합니다. 재무제표 원본은 약 3.3GB이고, 수급은 처음에 서너 시간 걸립니다. 한국투자증권 키는 조회에만 쓰며 주문 기능은 없습니다.

```powershell
uv run arbiter-collect dart
uv run arbiter-market facts
uv run arbiter-collect flows
uv run arbiter-market investors
```

## 텔레그램 알림 쓰기

텔레그램의 [BotFather](https://core.telegram.org/bots/features#botfather)에게 봇을 만들어 받은 토큰을 `.env`의 `TELEGRAM_BOT_TOKEN`에 넣고 다시 실행합니다. 회원은 화면의 텔레그램 알림에서 직접 연결합니다. `TELEGRAM_CHAT_ID`에 운영자의 대화방 번호를 넣으면 수집 실패나 멈춘 검증도 알려 줍니다.

## 자동 수집, 백업, 탐색 예약하기

평일 18시에 시세를 받아 시장 화면을 만들고, 날마다 새벽 3시 30분에 DB를 백업합니다. 토요일 새벽 4시 30분에는 탐색 에이전트가 규칙 12개를 시도합니다.

```powershell
powershell -ExecutionPolicy Bypass -File ops\register-collector.ps1
powershell -ExecutionPolicy Bypass -File ops\register-backup.ps1
powershell -ExecutionPolicy Bypass -File ops\register-explore.ps1
```

## 명령줄로 검증하기

`worker` 폴더에서 실행하며, 보고서는 `D:\arbiter-data\reports`에 남습니다. 차례로 전략 파일 검증, 탐색 에이전트, 모의 포트폴리오 계산입니다.

```powershell
uv run arbiter-verify run ..\contracts\examples\strategy-spec.momentum.json
uv run arbiter-verify explore --ideas 12
uv run arbiter-portfolio seed
uv run arbiter-portfolio replay --year 2025
```

초안을 읽은 뒤 잠가 둔 2026년 시세로 판정을 확정합니다. 전략마다 한 번뿐이고, 창에 "연다"라고 적어야 열립니다.

```powershell
uv run arbiter-verify final D:\arbiter-data\reports\<보고서 이름>.json
```

## 테스트 실행하기

DB가 켜져 있어야 합니다.

```powershell
cd worker
uv run pytest -n 5
cd ..
powershell -ExecutionPolicy Bypass -File ops\web.ps1 test
```


