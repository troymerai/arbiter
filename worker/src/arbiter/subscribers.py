"""회원이 신청한 텔레그램 개인 메시지: 대화방 잇기와 끊기, 누구에게 무엇을 보낼지, 글의 모양.

- 회원이 웹에서 만든 코드를 봇에게 보내면 이어진다. 웹은 이 컴퓨터에서만 열리므로 여기서 텔레그램에 물어본다.
- 검증 결과는 맡긴 사람에게만 보낸다. 종목, 투자자별 수급, 매수나 매도를 권하는 말은 보내지 않는다.
"""

from __future__ import annotations

import hashlib
import html
import threading
from collections.abc import Callable
from dataclasses import dataclass

import psycopg

from arbiter import notify
from arbiter.contracts import MarketPage
from arbiter.settings import pg_dsn, secret
from arbiter.wording import say

LINE = "━━━━━━━━━━━━━━━"
FOOT = f"{LINE}\n투자 권유가 아닙니다."
VERDICT = {"pass": "통과", "hold": "보류", "reject": "기각"}
POLL_SECONDS = 25
WELCOME = ("ARBITER 알림이 연결됐습니다.\n알림 종류는 ARBITER의 텔레그램 알림 화면에서 바꿀 수 있습니다.\n"
           "그만 받으려면 /stop 을 보내 주세요.")
HELP = "ARBITER의 텔레그램 알림 화면에서 연결 링크를 만들어 열어 주세요."
EXPIRED = "연결 코드가 만료됐거나 이미 사용됐습니다. ARBITER의 텔레그램 알림 화면에서 새로 만들어 주세요."
STOPPED = "알림을 해제했습니다. 다시 받으려면 ARBITER의 텔레그램 알림 화면에서 연결해 주세요."


# ---- 글의 모양


def _safe(text: str, most: int) -> str:
    """회원이 적은 글의 <와 &를 글자로 보이게 한다. 자른 뒤에 바꿔야 바뀐 글자가 잘리지 않는다."""
    return html.escape(text if len(text) <= most else text[:most] + "…")


def market_text(page: MarketPage, before: dict | None) -> str:
    """시장 요약 한 통. 그날 일어난 일이 아니라 종가 기준일을 앞에 적는다."""
    day, kospi, wide = page.as_of, page.indexes[0], page.breadth[0]
    up, flat, down = (int(x.replace(",", "")) for x in wide[1:4])
    was = f" (이전 {before['state']})" if before and before["state"] != page.state else f" ({page.state_days}거래일째)"
    mood = f" (전 거래일 {round(page.mood_line[-2][1])})" if len(page.mood_line) > 1 else ""
    return "\n".join([
        f"📅 <b>{day.month}월 {day.day}일({'월화수목금토일'[day.weekday()]}) 종가 기준</b>", LINE,
        f"시장 국면  <b>{html.escape(page.state)}</b>{html.escape(was)}",
        f"공포·탐욕  <b>{page.mood.score} {html.escape(page.mood.text)}</b>{mood}",
        f"{kospi[0]}  <b>{kospi[2]}</b>, 상승 종목 {up / max(1, up + flat + down):.0%}", FOOT])


def verdict_text(name: str, verdict: str, reason: str, minutes: int) -> str:
    return "\n".join(["🔎 <b>검증이 끝났습니다</b>", LINE, _safe(name, 100), f"판정  <b>{VERDICT[verdict]}</b>",
                      f"이유  {_safe(say(reason), 400)}", f"소요 시간  {minutes}분", FOOT])


def failed_text(name: str) -> str:
    return "\n".join(["⚠️ <b>검증이 중단됐습니다</b>", LINE, _safe(name, 100),
                      "오류로 검증을 마치지 못했습니다. 내 전략에서 다시 제출해 주세요."])


# ---- 누구에게


@dataclass(frozen=True)
class Done:
    """끝났거나 멈춘 검증 하나. short는 운영자에게 가는 글이라 번호와 판정만 있고, full은 맡긴 사람에게 간다."""

    job: int
    strategy: int
    short: str
    full: str
    failed: bool = False


def deliver(conn, chat: int | str, text: str) -> bool:
    """회원이 봇을 막았으면 연결을 지운다."""
    said = notify.send(text, chat, html=True)
    if said == notify.GONE:
        conn.execute("DELETE FROM telegram_links WHERE chat_id = %s", (chat,))
    return said == "보냄"


def ready(conn) -> bool:
    """웹을 새 판으로 다시 켜기 전에는 표가 없다. 그동안은 전처럼 운영자에게만 알린다."""
    return conn.execute("SELECT to_regclass('telegram_links')").fetchone()[0] is not None


def tell_market(conn, text: str, changed: bool) -> int:
    """신청한 대화방마다 한 통. 운영자의 대화방은 회원으로 이어져 있으면 그 설정을 따르고, 아니면 바뀐 날에만 보낸다."""
    rows = conn.execute("SELECT chat_id, bool_or(market = 'daily'), bool_or(market <> 'off') FROM telegram_links "
                        "WHERE chat_id IS NOT NULL GROUP BY chat_id").fetchall() if ready(conn) else []
    chats = [chat for chat, daily, some in rows if daily or (changed and some)]
    operator = secret("TELEGRAM_CHAT_ID")
    if changed and operator and operator not in {str(chat) for chat, *_ in rows}:
        chats.append(operator)
    return sum(deliver(conn, chat, text) for chat in chats)


def tell_done(conn, done: Done) -> None:
    """맡긴 사람이 이어져 있으면 그 사람에게, 아니면 운영자에게 번호만. 멈춘 것은 고쳐야 하므로 운영자도 안다."""
    row = conn.execute("SELECT l.chat_id, l.verdicts FROM strategies s JOIN telegram_links l ON l.member_id = s.owner_id "
                       "WHERE s.id = %s AND l.chat_id IS NOT NULL", (done.strategy,)).fetchone() if ready(conn) else None
    if row and row[1]:
        deliver(conn, row[0], done.full)
    if not row or (done.failed and str(row[0]) != secret("TELEGRAM_CHAT_ID")):
        notify.notify(done.short)


def tell_guest(conn) -> None:
    """한 사람 전용 링크에서 일어난 일을 운영자에게 알린다. 손님이 적은 글이나 전략 이름은 넣지 않는다."""
    if conn.execute("SELECT to_regclass('guest_links')").fetchone()[0] is None:
        return
    for (job,) in conn.execute(
            "UPDATE guest_links g SET told_job = q.id FROM (SELECT s.owner_id, max(q.id) AS id FROM verify_queue q "
            "JOIN strategies s ON s.id = q.strategy_id GROUP BY 1) q WHERE q.owner_id = g.member_id AND q.id > g.told_job "
            "RETURNING q.id").fetchall():
        notify.notify(f"손님이 검증을 맡겼습니다. 검증 {job}번입니다.")
    if conn.execute("UPDATE guest_links SET told_first = true WHERE first_at IS NOT NULL AND NOT told_first").rowcount:
        notify.notify("손님이 전용 링크로 처음 들어왔습니다.")
    if conn.execute("UPDATE guest_links SET told_end = true WHERE open AND until < now() AND NOT told_end").rowcount:
        notify.notify("전용 링크의 기간이 끝나 손님이 더 들어올 수 없습니다. "
                      "ops\\guest-link.ps1 close로 밖으로 이어진 길도 닫아 주세요.")


# ---- 잇기와 끊기


def answer(conn, message: dict) -> str | None:
    """봇이 받은 글 하나에 할 답. 개인 대화의 /start와 /stop 말고는 답하지 않는다."""
    chat, words = message.get("chat") or {}, (message.get("text") or "").split()
    if chat.get("type") != "private" or not words or words[0] not in ("/start", "/stop"):
        return None
    if words[0] == "/stop":
        return STOPPED if conn.execute("DELETE FROM telegram_links WHERE chat_id = %s", (chat["id"],)).rowcount else HELP
    if len(words) < 2:
        return HELP
    found = conn.execute("UPDATE telegram_links SET chat_id = %s, linked_at = now(), code_hash = NULL, code_until = NULL "
                         "WHERE code_hash = %s AND code_until > now()",
                         (chat["id"], hashlib.sha256(words[1].encode()).hexdigest())).rowcount
    return WELCOME if found else EXPIRED


class Listener:
    """봇에게 온 글을 물어본다. 한 봇에게 묻는 프로그램은 하나뿐이어야 한다."""

    def __init__(self, conn, call: Callable[..., tuple[int, dict]] = notify.call, send: Callable[..., str] = notify.send):
        self.conn, self.call, self.send, self.next = conn, call, send, None

    def start(self) -> bool:
        """봇 이름을 웹이 읽게 적는다. 처음이면 그동안 쌓인 글은 건너뛴다."""
        status, me = self.call("getMe", {})
        if status != 200:
            return False
        name = me["result"]["username"]
        row = self.conn.execute("SELECT next_update FROM telegram_bot WHERE username = %s", (name,)).fetchone()
        if row is None:
            status, old = self.call("getUpdates", {"offset": -1, "timeout": 0})
            if status != 200:
                return False
            row = (max((u["update_id"] + 1 for u in old["result"]), default=0),)
        self.next = row[0]
        self.conn.execute("INSERT INTO telegram_bot (username, next_update) VALUES (%s, %s) ON CONFLICT (one) DO UPDATE "
                          "SET username = excluded.username, next_update = excluded.next_update", (name, self.next))
        return True

    def once(self, wait: int = POLL_SECONDS) -> bool:
        """한 번 물어보고 답한다. 읽은 자리를 먼저 적어, 답하다 멈춰도 같은 글에 두 번 답하지 않는다."""
        if self.next is None and not self.start():
            return False
        status, got = self.call("getUpdates", {"offset": self.next, "timeout": wait, "allowed_updates": ["message"]},
                                timeout=wait + 10)
        if status != 200:
            return False
        for update in got["result"]:
            self.next = update["update_id"] + 1
            self.conn.execute("UPDATE telegram_bot SET next_update = %s", (self.next,))
            message = update.get("message") or {}
            if text := answer(self.conn, message):
                self.send(text, message["chat"]["id"])
        return True


def listen(stop: threading.Event, dsn: str | None = None) -> None:
    """작업 서버가 켜져 있는 동안 뒤에서 돈다. 인터넷이나 DB가 끊기면 잠시 쉬고 다시 한다."""
    while not stop.is_set():
        try:
            with psycopg.connect(dsn or pg_dsn(), autocommit=True, connect_timeout=5) as conn:
                if not ready(conn):
                    stop.wait(60)
                    continue
                listener = Listener(conn)
                while not stop.is_set():
                    if not listener.once():
                        stop.wait(60)
        except psycopg.Error as exc:
            print(f"텔레그램 연결을 잠시 쉽니다 ({type(exc).__name__})", flush=True)
            stop.wait(60)


def listen_in_background() -> threading.Event:
    stop = threading.Event()
    if secret("TELEGRAM_BOT_TOKEN"):
        threading.Thread(target=listen, args=(stop,), daemon=True, name="telegram").start()
    return stop
