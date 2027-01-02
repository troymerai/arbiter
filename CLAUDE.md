# ARBITER에서 코드를 쓸 때 지킬 규칙

## 하지 않는 것
- `git add`, `git commit`, `git push`는 사람이 직접 한다. 파일만 만들고 고친다.
- 인증키와 비밀번호를 화면, 로그, 파일에 적지 않는다. 오류 문구에도 주소를 그대로 넣지 않는다.
- 다음은 먼저 묻는다: 과거 시세 내려받기, 유료 결제, 서버 공개, 관문 숫자 변경, 봉인 구간 열기.
- 거래소 통계 화면을 프로그램으로 긁지 않는다(약관 금지). pykrx와 FinanceDataReader도 쓰지 않는다.
- 받은 전략 자료의 코드와 데이터를 저장소에 넣지 않는다. 규칙만 새로 구현한다.
- Kubernetes, Terraform, Airflow, 메시지 브로커를 넣지 않는다.

## 구조를 지키는 규칙
- `engine`은 LLM을 모른다. 숫자와 판정은 코드가 정하고 에이전트는 설명만 한다.
- 에이전트가 볼 수 있는 것은 `agents/graph.py`의 View로만 늘린다. 1차 반박에 백테스트 결과를 넣지 않는다.
- 봉인 구간(2026년)은 `market/store.py`의 판결 단계 함수로만 연다. `clean`에는 그 기간이 없다.
- 시장 상태 탭(`market_now`)만 2026년 시장 자료를 읽는다. `engine`, `agents`, `jobs`, `quality`에서 이 폴더를 부르지 않는다. 투자자별 수급과 VIX는 밖에 공개하는 서버에서 끈다. VIX는 어디에도 저장하지 않는다.
- 관문을 바꾸려면 `gates.v2.yaml`을 새로 만든다. v1은 고치지 않는다. 프롬프트도 첫 커밋 뒤에는 새 판 파일을 만든다.
- 형식은 `worker/src/arbiter/contracts.py`에서만 고치고 `contracts/schemas`를 다시 만든다. Java도 같은 파일을 읽는다.
- 회원에게 가는 텔레그램 글은 `subscribers.py`에서만 만든다. 수급, 종목 이름, 매수·매도를 권하는 말을 넣지 않고, 남의 전략 이름을 보내지 않는다.
- 화면의 쉬운 문장은 웹의 `EasyMarket`, `EasyReport`, `EasyPortfolio`에서만 그날 값으로 만든다. 저장된 글은 고치지 않고, 값을 읽지 못하면 그 문장을 뺀다.
- 기록장(`trial_ledger`, `verdict_ledger`)은 추가만 한다.
- 주소, 모델, 비용은 `config`에서만 바꾼다. 서버는 모두 127.0.0.1에만 연다. 8000, 8001, 8600~8602, 8610번은 Tracer가 쓴다.
- 에이전트의 모델은 `llm/server.py`의 `running()`으로만 켠다. Tracer와 번갈아 쓰는 약속(`llm/turn.py`)을 바꾸면 Tracer의 `app/engine.py`도 함께 바꾼다.

## 끝내기 전에
```
cd worker
uv run ruff check src tests
uv run pytest -n 5
powershell -File ..\ops\web.ps1 test
```
- 프롬프트, 모델, 에이전트 코드를 바꿨으면 `uv run arbiter-quality practice`로 다시 잰다. 시험 문제(`quality/test.v1.yaml`)는 고칠 때 보지 않는다.
- 문제를 고쳤으면 `docs/problems.md`에, 정한 것이 있으면 `docs/decisions.md`에 적는다.
- 글은 쉬운 한국어 문장으로 쓴다.
