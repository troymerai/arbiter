"""텔레그램 개인 메시지: 맡긴 사람에게만 가고, 한 번 쓴 코드는 다시 못 쓰고, 막은 사람에게는 다시 보내지 않는다."""

from __future__ import annotations

import hashlib
import uuid

import psycopg
import pytest

from arbiter import notify, subscribers
from arbiter.contracts import MarketPage
from arbiter.settings import REPO, pg_dsn
from tests.test_jobs import example, submit, web  # noqa: F401

db = [pytest.mark.db, pytest.mark.xdist_group("db")]
PAGE = MarketPage.model_validate_json((REPO / "contracts/examples/market-page.fake.json").read_text(encoding="utf-8"))


@pytest.fixture
def conn(web):  # noqa: F811
    with psycopg.connect(pg_dsn(db="arbiter_test"), autocommit=True) as one:
        if one.execute("SELECT to_regclass('telegram_links')").fetchone()[0] is None:
            pytest.skip("arbiter_test에 새 표가 없다. ops/web.ps1 test를 먼저 돌린다")
        one.execute("DELETE FROM telegram_links")
        yield one
        one.execute("DELETE FROM telegram_links")


@pytest.fixture
def sent(monkeypatch):
    """운영자의 대화방은 1번이다."""
    got = []
    monkeypatch.setattr(subscribers, "secret", lambda name: "1")
    monkeypatch.setattr(notify, "secret", lambda name: "1")
    monkeypatch.setattr(notify, "send", lambda text, chat="1", html=False: got.append((str(chat), text)) or "보냄")
    return got


def member(web, chat: int | None, conn, **settings) -> int:  # noqa: F811
    one = web.execute("INSERT INTO members (email, password_hash, display_name) VALUES (%s, 'x', '시험') RETURNING id",
                      (f"{uuid.uuid4()}@example.test",)).fetchone()[0]
    code = uuid.uuid4().hex
    web.execute("INSERT INTO telegram_links (member_id, code_hash, code_until) VALUES (%s, %s, now() + interval '1 minute')",
                (one, hashlib.sha256(code.encode()).hexdigest()))
    if chat:
        assert subscribers.answer(conn, said(f"/start {code}", chat)) == subscribers.WELCOME
    for name, value in settings.items():
        web.execute(f"UPDATE telegram_links SET {name} = %s WHERE member_id = %s", (value, one))
    return one


def said(text: str, chat: int = 7, kind: str = "private") -> dict:
    return {"chat": {"id": chat, "type": kind}, "text": text}


def chats(conn) -> list:
    return [c for c, in conn.execute("SELECT chat_id FROM telegram_links WHERE chat_id IS NOT NULL ORDER BY 1")]


class TestLinking:
    pytestmark = db

    def test_a_code_links_once_and_stop_forgets_the_room(self, web, conn):  # noqa: F811
        one = member(web, None, conn)
        web.execute("UPDATE telegram_links SET code_hash = %s WHERE member_id = %s", (hashlib.sha256(b"abc").hexdigest(), one))
        assert subscribers.answer(conn, said("/start abc", kind="group")) is None  # 여럿이 보는 방에는 잇지 않는다
        assert subscribers.answer(conn, said("/start xyz")) == subscribers.EXPIRED and chats(conn) == []
        assert subscribers.answer(conn, said("/start abc")) == subscribers.WELCOME and chats(conn) == [7]
        assert subscribers.answer(conn, said("/start abc", chat=8)) == subscribers.EXPIRED and chats(conn) == [7]
        assert subscribers.answer(conn, said("안녕")) is None and subscribers.answer(conn, said("/start")) == subscribers.HELP
        assert subscribers.answer(conn, said("/stop")) == subscribers.STOPPED and chats(conn) == []

    def test_an_old_code_does_nothing(self, web, conn):  # noqa: F811
        one = member(web, None, conn)
        web.execute("UPDATE telegram_links SET code_hash = %s, code_until = now() - interval '1 second' WHERE member_id = %s",
                    (hashlib.sha256(b"old").hexdigest(), one))
        assert subscribers.answer(conn, said("/start old")) == subscribers.EXPIRED

    def test_listener_skips_what_piled_up_and_never_answers_twice(self, web, conn):  # noqa: F811
        name, asked, replies = f"bot{uuid.uuid4().hex}", [], []
        box = [{"update_id": 40, "message": said("/stop")}]

        def call(method, body, timeout=15):
            asked.append((method, body.get("offset")))
            if method == "getMe":
                return 200, {"result": {"username": name}}
            start = body["offset"] if body["offset"] >= 0 else box[-1]["update_id"]
            return 200, {"result": [u for u in box if u["update_id"] >= start]}

        make = lambda: subscribers.Listener(conn, call, lambda text, chat: replies.append((chat, text)))  # noqa: E731
        first = make()
        assert first.once(0) and replies == [] and asked[-1] == ("getUpdates", 41)
        box += [{"update_id": 41, "message": said("/start")}, {"update_id": 42, "edited_message": {}}]
        assert first.once(0) and replies == [(7, subscribers.HELP)]
        again = make()  # 껐다 켜도 읽은 자리에서 이어 간다
        assert again.once(0) and asked[-1] == ("getUpdates", 43) and len(replies) == 1
        again.call = lambda *a, **k: (409, {})  # 다른 프로그램이 같은 봇에게 묻고 있다
        assert not again.once(0)


class TestWhoGetsWhat:
    pytestmark = db

    def test_market_goes_to_those_who_asked(self, web, conn, sent):  # noqa: F811
        member(web, 11, conn)
        member(web, 12, conn, market="daily")
        member(web, 13, conn, market="off")
        member(web, 12, conn)  # 한 사람이 계정 두 개를 이어도 한 통만 간다
        assert subscribers.tell_market(conn, "글", changed=False) == 1 and [c for c, _ in sent] == ["12"]
        sent.clear()
        assert subscribers.tell_market(conn, "글", changed=True) == 3 and sorted(c for c, _ in sent) == ["1", "11", "12"]
        member(web, 1, conn, market="off")  # 운영자도 회원으로 이으면 고른 대로 따른다
        sent.clear()
        assert subscribers.tell_market(conn, "글", changed=True) == 2

    def test_a_result_goes_only_to_its_owner(self, web, conn, sent):  # noqa: F811
        job = submit(web, example("momentum"))
        strategy, owner = web.execute("SELECT s.id, s.owner_id FROM strategies s JOIN verify_queue q ON q.strategy_id = s.id "
                                      "WHERE q.id = %s", (job,)).fetchone()
        done = subscribers.Done(job, strategy, "번호만", "이름과 이유")
        subscribers.tell_done(conn, done)
        assert sent == [("1", "번호만")]  # 이은 사람이 없으면 운영자에게 번호만
        member(web, 21, conn)
        web.execute("INSERT INTO telegram_links (member_id) VALUES (%s)", (owner,))
        conn.execute("UPDATE telegram_links SET chat_id = 22, linked_at = now() WHERE member_id = %s", (owner,))
        sent.clear()
        subscribers.tell_done(conn, done)
        assert sent == [("22", "이름과 이유")]
        sent.clear()
        subscribers.tell_done(conn, subscribers.Done(job, strategy, "번호만", "이름", failed=True))
        assert sent == [("22", "이름"), ("1", "번호만")]
        web.execute("UPDATE telegram_links SET verdicts = false WHERE member_id = %s", (owner,))
        sent.clear()
        subscribers.tell_done(conn, done)
        assert sent == []

    def test_a_room_that_blocked_the_bot_is_forgotten(self, web, conn, monkeypatch):  # noqa: F811
        member(web, 31, conn)
        monkeypatch.setattr(notify, "send", lambda *a, **k: notify.GONE)
        assert not subscribers.deliver(conn, 31, "글") and chats(conn) == []


def test_messages_carry_the_day_and_no_flows():
    text = subscribers.market_text(PAGE, {"state": "다른 국면"})
    day = PAGE.as_of
    assert f"{day.month}월 {day.day}일" in text and "종가 기준" in text and "이전 다른 국면" in text and PAGE.state in text
    assert "오늘" not in text and "투자 권유가 아닙니다" in text
    assert not any(x in text for x in ("외국인", "기관", "개인", "수급", "순매수"))
    assert f"{PAGE.state_days}거래일째" in subscribers.market_text(PAGE, {"state": PAGE.state})


def test_names_cannot_break_the_message():
    text = subscribers.verdict_text("<b>A&B</b>", "hold", "비교 기준보다 <5%p" + "가" * 900, 4)
    assert "&lt;b&gt;A&amp;B&lt;/b&gt;" in text and "벤치마크보다 &lt;5%p" in text and len(text) < 1000
    assert "<b>보류</b>" in text and "&lt;i&gt;" in subscribers.failed_text("<i>")


class TestGuest:
    pytestmark = db

    @pytest.fixture
    def owner(self, conn):
        with psycopg.connect(pg_dsn("arbiter_owner", "arbiter_test"), autocommit=True) as one:
            yield one

    def test_operator_hears_once_about_each_thing_the_guest_did(self, web, conn, owner, sent):  # noqa: F811
        subscribers.tell_guest(conn)  # 다른 시험이 남긴 손님
        sent.clear()
        job = submit(web, example("momentum"))
        one = conn.execute("SELECT s.owner_id FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id WHERE q.id = %s",
                           (job,)).fetchone()[0]
        owner.execute("INSERT INTO guest_links (member_id, token_hash, until, daily, open, told_job) "
                      "VALUES (%s, %s, now() + interval '1 day', 5, true, %s)", (one, uuid.uuid4().hex, job))
        submit(web, example("momentum"))  # 회원이 맡긴 것은 알리지 않는다
        subscribers.tell_guest(conn)
        assert sent == []
        web.execute("UPDATE guest_links SET first_at = now() WHERE member_id = %s", (one,))
        subscribers.tell_guest(conn)
        assert [text for _, text in sent] == ["손님이 전용 링크로 처음 들어왔습니다."] and sent[0][0] == "1"
        owner.execute("UPDATE guest_links SET told_job = 0 WHERE member_id = %s", (one,))
        subscribers.tell_guest(conn)
        assert sent[1][1] == f"손님이 검증을 맡겼습니다. 검증 {job}번입니다."
        owner.execute("UPDATE guest_links SET until = now() - interval '1 minute' WHERE member_id = %s", (one,))
        subscribers.tell_guest(conn)
        assert "기간이 끝나" in sent[2][1] and "\\guest-link.ps1 close" in sent[2][1]
        subscribers.tell_guest(conn)
        assert len(sent) == 3 and not any(example("momentum")["name"] in text for _, text in sent)

    @pytest.mark.parametrize("sql", ["UPDATE guest_links SET until = now() + interval '1 year'", "UPDATE guest_links SET open = true",
                                     "DELETE FROM guest_links", "INSERT INTO guest_links (member_id, token_hash, until, daily) VALUES (1, 'x', now(), 1)"])
    def test_only_the_owner_opens_or_extends_the_link(self, web, conn, sql):  # noqa: F811
        for who in (web, conn):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                who.execute(sql)
