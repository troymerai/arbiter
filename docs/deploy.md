# 서버에 올리는 법

아직 서버에 올리지 않았다. 이 PC에서 같은 파일로 켜 보고 로그인, 표 만들기, 백업, 되살리기가 되는 것까지 확인했다(2027-01-01).
아래에서 **[사람]** 이 붙은 일은 계정을 만들거나 밖에 여는 일이라 사람이 직접 한다.

## 무엇이 어디에서 도나

![초대받은 회원이 서버의 웹에 로그인해 전략을 제출하면 집 PC가 대기열에서 가져가 검증하고 결과를 돌려주는 배포 계획](images/architecture-plan.svg)

| 곳 | 도는 것 | 까닭 |
|---|---|---|
| 서버 | 웹, DB, 매일 백업 | 늘 켜져 있어야 한다 |
| 집 PC | 모델, 시세, 검증 작업, 수집 | GPU와 시세가 집에 있다. 시세 원본은 약관 때문에 서버에 두지 않는다 |

집 PC가 서버의 대기열에서 일감을 가져간다. 서버는 집 PC에 접속하지 않으므로 집 공유기를 열 필요가 없다.
집 PC가 꺼져 있으면 웹은 그대로 열리고 검증만 기다린다. 수집기도 다시 켜면 빠진 거래일부터 채운다. 처음 계획에서는 수집도 서버로 옮기려 했으나, 시세 원본을 집 밖에 두지 않으려고 집에 남겼다.

## 처음 올리기

1. **[사람]** 서버를 만든다. 무료로 쓸 수 있는 [Oracle Cloud](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)를 먼저 해 보고, 안 되면 집 PC에서 그대로 연다.
2. **[사람]** 서버와 집 PC에 [Tailscale](https://tailscale.com/kb/1017/install)을 깔고 같은 계정으로 묶는다.
3. 서버에 Docker를 깔고 저장소를 받는다. `ops/server/.env.example`을 `ops/server/.env`로 복사해 `POSTGRES_PASSWORD`에 새로 만든 긴 비밀번호를 넣는다. 집 PC에서 쓰던 것과 다르게 한다.
4. 켠다. 처음에는 이미지를 만드느라 몇 분 걸린다.
```
docker compose -f ops/server/compose.yaml --env-file ops/server/.env up -d --build
```
5. 첫 초대 코드를 본다.
```
docker compose -f ops/server/compose.yaml --env-file ops/server/.env logs web | grep "초대 코드"
```
6. 집 PC에서 서버의 DB로 가는 길을 낸다. DB는 서버 안에만 열려 있으므로 SSH로 잇는다.
```
ssh -N -L 5433:127.0.0.1:5432 <서버 이름>
```
7. 집 PC의 `.env`에서 `POSTGRES_PASSWORD`를 서버의 것으로 바꾸고, 5433번으로 붙게 해서 작업을 켠다.
```powershell
$env:ARBITER_PG_PORT = '5433'; uv run arbiter-verify work
```
8. **[사람]** 여기까지 잘 되면 밖에 연다. [Tailscale Funnel](https://tailscale.com/kb/1223/funnel)이 https 주소를 만들어 준다. 이 줄을 치는 순간 누구나 로그인 화면을 볼 수 있다.
```
tailscale funnel 8710
```

## 열기 전에 확인할 것

- [ ] 첫 화면이 로그인으로 가고, 초대 코드 없이는 가입할 수 없다
- [ ] 가입하면 투자 권유가 아니라는 안내가 먼저 나오고, 동의해야 다른 화면이 열린다. 안내문은 사람이 한 번 읽고 고친다
- [ ] 운영 기록 화면에서 검증 작업, 시세 수집, 백업이 모두 정상이다
- [ ] 서버의 방화벽이 22번 말고 모두 닫혀 있다. 5432번과 8710번은 서버 안(127.0.0.1)에만 열려 있다
- [ ] 백업 하나를 빈 DB에 되살려 본다
- [ ] 운영자가 비밀번호를 잊었을 때 서버에서 쓸 명령을 만든다. `ops/reset-code.ps1`은 이 PC의 DB만 다룬다
- [ ] 시장 화면에 외국인, 기관, 개인 수급이 보이지 않는다. 한국투자증권 약관(고객) 제5조 3항이 받은 시세를 제3자에게 주지 못하게 하기 때문이다. `ops/server/compose.yaml`의 `ARBITER_MARKET_FLOWS: "false"`가 끈다. 집 PC를 그대로 밖에 열 때는 `web/src/main/resources/application.yaml`의 `market-flows`를 `false`로 바꾼다
- [ ] 시장 화면에 VIX가 보이지 않는다. Cboe의 약관이 허락 없이 남에게 보이는 것을 막기 때문이다. `ops/server/compose.yaml`의 `ARBITER_VIX_URL: ""`가 끄고, 집 PC를 그대로 열 때는 `application.yaml`의 `vix-url`을 비운다. 계속 보이고 싶으면 출처를 적는 조건으로 쓸 수 있는 FRED의 VIXCLS로 바꾼다(무료 인증키가 필요하고, 저장은 금지다)
- [ ] 히트맵의 업종 이름은 한국투자증권에서 받은 것이다. 남에게 보여도 되는지 물어보거나, 거래소의 업종 분류를 정식으로 받아 바꾼다
- [ ] 텔레그램을 묻는 작업 서버는 집 PC 한 대만 켠다. 같은 봇에게 두 곳이 물으면 텔레그램이 거절한다(HTTP 409)

## 백업과 되살리기

서버는 날마다 03:30에 `ops/server/backups`에 뜨고 14일이 지난 것은 지운다. 집 PC는 `ops\backup.ps1`이 같은 일을 하며 `ops\register-backup.ps1`로 예약한다. 서버의 백업은 서버가 망가지면 같이 사라지므로 가끔 집 PC로 옮긴다.
```
docker compose -f ops/server/compose.yaml --env-file ops/server/.env run --rm backup once
docker compose -f ops/server/compose.yaml --env-file ops/server/.env run --rm --entrypoint pg_restore backup -U postgres -d <빈 DB> /backups/<파일>
```

## 회원이 탈퇴하면

이메일과 이름, 비밀번호, 로그인 기록, 텔레그램 대화방 번호를 지운다. 돌려 본 규칙과 판정은 누구의 것인지 모르게 남는다. DB에서 `arbiter_owner`로 한다.
```sql
DELETE FROM telegram_links WHERE member_id = (SELECT id FROM members WHERE email = '<이메일>');
DELETE FROM logins WHERE member_id = (SELECT id FROM members WHERE email = '<이메일>');
DELETE FROM resets WHERE member_id = (SELECT id FROM members WHERE email = '<이메일>');
UPDATE members SET email = 'left-' || id || '@arbiter.invalid', display_name = '탈퇴', password_hash = '{bcrypt}!' WHERE email = '<이메일>';
```
