# ARBITER

투자 전략을 말로 적으면, 여러 LLM 에이전트가 그 전략이 정말 통하는지 의심하고 검사해 판결 보고서를 쓰는 서비스다. 졸업 작품으로 만들고 있다.

[English](README.en.md)

- 숫자와 판정은 코드가 정한다. 에이전트는 허점을 찾고 이유를 설명한다.
- 1차 반박 에이전트는 백테스트 결과를 보지 못한 채 전략의 약점을 먼저 적는다. 결과에 맞춰 말을 바꾸는 일을 막으려는 것이다.
- 2026년 시세는 따로 잠가 두고 마지막 판결에서 전략마다 한 번만 연다.
- 기각된 결과도 지우지 못하게 기록장에 남긴다.

매매를 권하는 서비스가 아니다. 과거 성과는 앞으로의 수익을 보장하지 않는다.

## 검증 순서

1. 검증 설계: 전략에 맞는 추가 검사를 고른다.
2. 1차 반박: 결과 없이 약점을 적는다.
3. 백테스트: 비용, 거래정지, 상하한가, 상장폐지를 넣어 2022~2025년을 돌린다.
4. 2차 반박: 결과를 보고 반박을 확인한다. 추가 검사를 두 번까지 더 요청할 수 있다.
5. 판결: 관문 8개로 통과, 판단 보류, 기각을 정하고 보고서를 쓴다.

## 첫 결과 (초안)

누구나 아는 고전 전략 5개를 시가총액 상위 300종목으로 돌렸다. 기간은 2022년부터 2025년까지이고 비용을 뺀 값이다. 비교 기준은 연 5.3%다. 봉인 구간은 아직 열지 않았으니 확정된 판정이 아니다.

| 전략 | 연수익률 | 기준과의 차이 | 판정 | 걸린 이유 |
|---|---|---|---|---|
| 12-1 모멘텀 | 12.7% | +7.3%p | 판단 보류 | 우연이 아닐 확률 81.7%. 가장 많이 번 5종목을 빼면 기준에 진다 |
| 20일·60일 이동평균 | 7.1% | +1.8%p | 기각 | 날짜 수를 조금 바꾸면 10개 중 3개만 기준을 이긴다 |
| 250일 신고가 돌파 | 6.8% | +1.5%p | 기각 | 비용이 두 배가 되면 기준에 진다 |
| 저변동성 | 5.9% | +0.6%p | 판단 보류 | 우연이 아닐 확률 71.0%. 성과가 한 해에 몰렸다 |
| 1주 단기 반전 | -14.2% | -19.5%p | 기각 | 1년에 자산을 44번 바꿔 비용으로 무너진다 |

에이전트가 결함을 찾는지도 따로 잰다. 연습 12쌍에서 결함 12개를 모두 찾았고, 정상 12개를 잘못 의심한 것은 없었다. 지시문을 고칠 때 본 문제라서 실력을 보여 주는 숫자는 아니다. 처음 보는 시험 60쌍은 사람이 문제를 확정한 뒤에 한 번 푼다.

## 폴더

| 폴더 | 내용 |
|---|---|
| `contracts` | Python과 Java가 같이 읽는 JSON 형식과 예시 |
| `config` | 관문, 자료 구간, 비용, 모델 설정 |
| `worker` | 수집기, 백테스트 엔진, 에이전트, 검증 작업 처리기 (Python 3.13) |
| `web` | 초대 로그인, 대기열, 검증 기록장 (Java 25, Spring Boot 4.2) |
| `quality` | 에이전트가 결함을 찾는지 재는 문제와 기준 |
| `ops` | DB, 웹, 추적 화면을 켜는 스크립트와 수집 예약 |
| `docs` | 결정 기록과 문제를 고친 기록 |

시세, 모델, 보고서, 기록은 저장소 밖 `D:\arbiter-data`에 둔다.

## 준비

필요한 것: Windows 11, VRAM 16GB 그래픽카드, PostgreSQL 18, JDK 25, llama.cpp(CUDA), uv. 모두 `D:\arbiter-data\tools`에 둔다.

1. `.env.example`을 `.env`로 복사하고 값을 채운다. 공공데이터포털, 한국은행 키와 `POSTGRES_PASSWORD`가 있으면 시작할 수 있다.
2. `worker` 폴더에서 `uv sync`를 실행한다.
3. `ops\pg-init.ps1`로 DB를 만들고 `ops\web.ps1`을 한 번 켜서 표를 만든다.
4. 시세를 받고 검사한다: `uv run arbiter-collect backfill`, `uv run arbiter-market build`
5. `ops\register-collector.ps1`로 평일 18시 수집을 예약한다.

## 쓰는 법

DB를 켠다(PC를 껐다 켰을 때).
```powershell
powershell -ExecutionPolicy Bypass -File ops\pg-start.ps1
```
웹을 켠다. 주소는 http://127.0.0.1:8710 이다. 회원이 없으면 첫 초대 코드가 창에 한 번 나온다.
```powershell
powershell -ExecutionPolicy Bypass -File ops\web.ps1
```
웹에서 맡긴 검증을 처리한다(`worker` 폴더에서).
```powershell
uv run arbiter-verify work
```
전략 파일을 바로 검증한다. 보고서는 `D:\arbiter-data\reports`에 HTML로 남는다.
```powershell
uv run arbiter-verify run ..\contracts\examples\strategy-spec.momentum.json
```
초안을 읽고 나서 2026년 봉인 구간을 열어 판정을 확정한다. 전략마다 한 번뿐이고, 창에 "연다"라고 적어야 열린다.
```powershell
uv run arbiter-verify final D:\arbiter-data\reports\<보고서 이름>.json
```
에이전트가 단계마다 무엇을 읽고 썼는지 본다. 주소는 http://127.0.0.1:6006 이다.
```powershell
powershell -ExecutionPolicy Bypass -File ops\phoenix-start.ps1
```

## 시험

```powershell
uv run pytest -n 5
```
```powershell
powershell -ExecutionPolicy Bypass -File ops\web.ps1 test
```

## 자료 출처

시세와 종목 정보: 금융위원회, 공공데이터포털. 금리: 한국은행 ECOS.
