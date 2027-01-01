# ARBITER

투자 전략을 골라서 만들거나 평소 말로 적으면, 여러 AI 에이전트가 허점을 찾고 백테스트로 확인해 통과, 보류, 기각 가운데 하나로 판정하는 웹 서비스입니다. 숫자 계산과 판정은 AI가 아니라 코드가 맡고, AI는 약점을 찾아 이유를 설명합니다.

[English](README.en.md)

<a href="docs/images/strategy.png"><img src="docs/images/strategy.png" width="49%" alt="말로 적은 이동평균 전략을 어떤 상품 중에서, 언제 사고 언제 파는지로 옮겨 보여 주고, 맡기기 전에 두 가지를 묻는 화면"></a>
<a href="docs/images/report.png"><img src="docs/images/report.png" width="49%" alt="12-1 모멘텀 전략을 보류로 판정한 보고서. 평균보다 많이 벌었지만 운이었을 수 있다는 결론, 100만 원으로 시작했을 때의 그래프, 보류한 이유 세 가지가 차례로 보인다"></a>

<sub>왼쪽은 적은 전략을 규칙으로 옮겨 확인받는 화면, 오른쪽은 판결 보고서입니다. 왼쪽 전략은 시연용입니다.</sub>

졸업 작품이며 매매를 권하지 않습니다. 과거 성과는 앞으로의 수익을 보장하지 않습니다.

## 주요 기능

- **골라서 전략 만들기**: 어떤 상품 중에서, 무엇을 보고, 얼마 동안, 몇 개를, 얼마나 자주 바꿀지 다섯 가지만 고르면 바로 검증을 맡길 수 있습니다.
- **말로 전략 적기**: "20일선이 60일선을 뚫고 올라가면 사고, 내려가면 판다"처럼 적으면 규칙으로 옮겨 보여 주고, 맞다고 확인한 뒤에 검증합니다. 계산할 수 없는 조건은 비슷한 것으로 바꾸지 않고 할 수 없다고 알려 줍니다.
- **결과를 모르는 반박**: 1차 반박 에이전트는 백테스트 결과를 보지 못한 채 약점을 먼저 적습니다. 그래서 반박이 결과를 본 뒤에 지어낸 것이 아님을 기록으로 확인할 수 있습니다.
- **심사 기준 8개**: 비용을 뺀 성과, 우연이 아닐 확률, 숫자를 조금 바꿔도 이기는지 등을 코드가 계산해 판정합니다. 비슷한 전략을 여러 번 시험할수록 기준이 높아지고, 이름만 바꿔 다시 내도 횟수가 이어집니다.
- **지울 수 없는 기록장**: 기각된 결과도 모두 남습니다. 2026년 시세는 따로 잠가 두고 마지막 판결에서 전략마다 한 번만 엽니다.
- **쉬운 결론**: 화면마다 "평균보다 많이 벌었지만, 운이었을 수 있어요"처럼 결론을 먼저 말하고, 이유와 숫자는 눌러서 볼 수 있습니다. 문장은 그날 값에 따라 코드가 만듭니다.
- **시장 상태**: 로그인하면 코스피의 국면(상승·하락, 안정·불안), 공포·탐욕 지수, 미국 VIX와 금융 스트레스 지수, 업종 히트맵, 지수·업종·ETF의 수익률과 수급, 국면별 전략 성과가 먼저 보입니다. 매매 신호가 아니며, 여기에 쓰는 2026년 시세는 전략 검증에 들어가지 않습니다.
- **모의 포트폴리오와 탐색**: 통과한 전략을 모아 모의로 운용하고 분기마다 재심사합니다. 에이전트가 스스로 낸 규칙도 같은 순서로 검증합니다.
- **텔레그램 알림**: 화면에서 신청하면 시장 국면이 바뀐 날과 맡긴 검증이 끝났을 때 개인 메시지를 보냅니다. 받을 종류를 고르거나 언제든 해제할 수 있습니다.

## 아키텍처

PC 한 대에서 실행되며, 적은 글과 규칙은 외부로 전송되지 않습니다. 인터넷은 시세와 재무제표를 받을 때와 텔레그램 알림에만 씁니다. 개인 메시지를 신청하면 그 회원의 전략 이름, 판정, 이유가 텔레그램을 거쳐 본인에게 갑니다.

![회원이 말로 적은 전략을 규칙으로 옮기고, 1차 반박, 백테스트, 2차 반박을 거쳐 코드가 심사 기준 8개로 판정한 뒤 보고서를 보여 주는 현재 구조](docs/images/architecture-now.svg)

아래는 초대한 사람이 밖에서도 쓸 수 있도록 웹과 DB를 서버로 옮기는 배포 계획입니다. 서버에 올릴 파일은 준비했지만 아직 공개하지 않았습니다. 순서는 [배포 안내](docs/deploy.md)에 있습니다.

![초대받은 회원이 서버의 웹에 로그인해 전략을 제출하면 집 PC가 대기열에서 가져가 검증하고 결과를 돌려주는 배포 계획](docs/images/architecture-plan.svg)

## 기술 스택

- **에이전트와 백테스트**: Python 3.13, LangGraph, Polars, NumPy
- **웹**: Java 25, Spring Boot 4.2, Thymeleaf
- **저장소**: PostgreSQL 18, Parquet
- **모델**: Qwen4-35B-A3B(llama.cpp), 호출 기록은 Phoenix
- **자료**: 공공데이터포털 시세, 한국은행 금리, OpenDART 재무제표, 한국투자증권 수급, 시카고옵션거래소 VIX, 미국 금융조사국 금융 스트레스 지수

## 정확도

| 평가 항목 | 문항 수 | 정확도 |
| --- | ---: | ---: |
| 결함이 있는 전략에서 결함 찾기 (1차 반박) | 60 | 97% |
| 결함이 없는 전략을 의심하지 않기 (1차 반박) | 60 | 85% |
| 말로 적은 전략을 규칙으로 옮기기 | 40 | 100% |
| 설명까지 맞음: 결함 유형을 맞힌 답 | 20 | 95% |
| 설명까지 맞음: 결함 유형이 정답과 다른 답 | 20 | 30% |

- 평가 문항과 정답은 AI(Claude)가 만들고 확인했으며, 사람이 검수하지는 않았습니다. 설명이 맞는지도 Claude가 채점했습니다.
- 결함 찾기는 지시문을 확정한 뒤 처음 보는 문항으로 평가했습니다. 규칙 옮기기는 지시문을 고칠 때 참고한 문항이라 처음 보는 문장에서는 더 낮을 수 있습니다.
- 다른 AI 모델(Gemma 4 12B)에도 설명 채점을 맡겨 보았지만 Claude의 채점과 62.5%만 같아 쓰지 않았습니다.

같은 60쌍을 세 구조로 세 번씩 풀어, 결과를 가리거나 에이전트를 나누면 더 정확한지도 확인했습니다.

| 구조 | 정확도 | 정상 60개 중 잘못 의심 (세 번) |
| --- | ---: | ---: |
| 에이전트 하나가 결과를 보고 두 번 검토 | 95.0% | 6, 4, 6 |
| 결과를 보고 반박한 뒤 다른 에이전트가 판결 | 94.2% | 7, 5, 7 |
| 결과를 가리고 반박한 뒤 다른 에이전트가 판결 (ARBITER 방식) | 92.2% | 10, 8, 9 |

차이는 모두 우연일 수 있는 크기여서, 결과를 가리거나 에이전트를 나누면 더 정확하다는 증거는 얻지 못했습니다. 평가 방법과 전체 결과는 [품질 검사](quality/README.md)와 [결정 기록](docs/decisions.md)에 있습니다.

## 처리 속도

| 작업 | 걸린 시간 |
| --- | ---: |
| 말로 적은 전략 하나를 규칙으로 옮기기 | 약 5초 |
| 전략 하나를 검증하고 보고서 쓰기 | 3분 35초 |
| 탐색 에이전트가 규칙 하나를 내고 시험하기 | 약 1분 |

VRAM 16GB 그래픽카드 한 장을 단 PC에서 로컬 모델로 측정했습니다. 검증 시간은 전략 13개의 중앙값이며, 모델을 켜는 시간은 뺐습니다.

## 실행하기

Windows 11의 PowerShell 기준입니다. 시작하기 전에 네 가지를 준비합니다.

- [공공데이터포털](https://www.data.go.kr)과 [한국은행 ECOS](https://ecos.bok.or.kr/api) 인증키 (무료)
- VRAM 16GB 이상의 NVIDIA 그래픽카드
- `D:\arbiter-data\tools`에 압축을 푼 PostgreSQL 18(`pgsql-18`), JDK 25(`jdk-25`), llama.cpp CUDA판(`llama.cpp`)
- `D:\arbiter-data\models`에 내려받은 [모델](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF)(약 37GB)과 [한국어 보정 파일](https://huggingface.co/LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA). 폴더와 파일 이름은 [agents.yaml](config/agents.yaml)에 있습니다.

**1. 내려받기**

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

**2. 설정**

메모장에 열린 `.env`에서 아래 항목을 채우고 저장합니다. DB 비밀번호는 새로 정해 적습니다.

```ini
DATA_GO_KR_API_KEY=발급받은_공공데이터포털_인증키
ECOS_API_KEY=발급받은_한국은행_인증키
POSTGRES_PASSWORD=새로_정한_비밀번호
```

**3. DB와 시세 준비**

처음 한 번만 합니다.

```powershell
powershell -ExecutionPolicy Bypass -File ops\pg-init.ps1
cd worker
uv sync
uv run arbiter-collect backfill
uv run arbiter-market build
cd ..
```

**4. 실행**

```powershell
powershell -ExecutionPolicy Bypass -File ops\start.ps1
```

웹과 검증 작업 프로그램이 각각 `ARBITER 웹`, `ARBITER 검증` 창으로 켜지고 브라우저에 `http://127.0.0.1:8710`이 열립니다. 처음이면 `ARBITER 웹` 창에 나온 초대 코드로 가입합니다.

종료하려면 두 창을 닫습니다. PC를 다시 켠 뒤나 코드를 바꾼 뒤에는 4번만 다시 하면 됩니다. 켜져 있던 창은 닫고 새로 켭니다.

<details>
<summary>재무와 수급 전략까지 쓰기</summary>

`.env`에 [OpenDART](https://opendart.fss.or.kr) 인증키와 [한국투자증권 오픈API](https://apiportal.koreainvestment.com) 키를 더 넣고 `worker` 폴더에서 실행합니다. 재무제표 원본은 약 3.3GB이고, 수급은 처음에 서너 시간 걸립니다. 한국투자증권 키는 조회에만 쓰며 주문 기능은 없습니다.

```powershell
uv run arbiter-collect dart
uv run arbiter-market facts
uv run arbiter-collect flows
uv run arbiter-market investors
```

</details>

<details>
<summary>자동 수집, 백업, 탐색 예약하기</summary>

평일 18시에 시세를 받아 시장 화면을 만들고, 날마다 새벽 3시 30분에 DB를 백업합니다. 토요일 새벽 4시 30분에는 탐색 에이전트가 규칙 12개를 시도합니다.

```powershell
powershell -ExecutionPolicy Bypass -File ops\register-collector.ps1
powershell -ExecutionPolicy Bypass -File ops\register-backup.ps1
powershell -ExecutionPolicy Bypass -File ops\register-explore.ps1
```

</details>

<details>
<summary>명령줄로 검증하기</summary>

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

</details>

<details>
<summary>테스트 실행하기</summary>

DB가 켜져 있어야 합니다.

```powershell
cd worker
uv run pytest -n 5
cd ..
powershell -ExecutionPolicy Bypass -File ops\web.ps1 test
```

</details>

## 한계

- 2020년 이후의 한국 주식과 ETF만 하루 단위로 검증합니다. 장중 매매와 해외 주식은 지원하지 않습니다.
- 주식의 현금 배당은 시세에 없어 수익률에서 빠집니다. 배당이 많은 전략은 실제보다 낮게 나올 수 있습니다.
- 모든 판정은 2026년 시세를 열기 전의 초안입니다.
- 결함이 없는 전략도 의심하는 경우가 있고, 보고서의 낱말이 어색하거나 해석 설명이 규칙과 조금 어긋나는 경우도 일부 남아 있습니다.
