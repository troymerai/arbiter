"""텔레그램으로 알린다. 운영자에게는 .env에 적힌 대화방으로, 신청한 회원에게는 회원이 이은 대화방으로 보낸다.

토큰이 주소에 들어가므로 주소와 오류 내용을 어디에도 적지 않는다.
운영자에게는 회원의 전략 이름이나 글을 보내지 않는다. 회원에게 보내는 글은 subscribers.py가 만든다.
"""

from __future__ import annotations

import logging

import httpx

from arbiter.settings import secret

LONGEST = 3500  # 텔레그램의 한 번 길이 제한은 4096자다
GONE = "실패 (HTTP 403)"  # 받는 사람이 봇을 막았다


def call(method: str, body: dict, *, post=None, timeout: float = 15) -> tuple[int, dict]:
    """응답 번호와 답. 이어지지 않으면 번호가 0이고 답에 오류의 종류만 있다."""
    logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx는 INFO에서 주소를 통째로 적는다
    try:
        reply = (post or httpx.post)(f"https://api.telegram.org/bot{secret('TELEGRAM_BOT_TOKEN')}/{method}",
                                     json=body, timeout=timeout)
        return reply.status_code, reply.json() if reply.content else {}
    except (httpx.HTTPError, ValueError) as exc:
        return 0, {"problem": type(exc).__name__}


def send(text: str, chat: str | int = "", *, html: bool = False, post=None) -> str:
    """보내고 결과를 한 단어로 돌려준다. 실패해도 하던 일은 멈추지 않는다."""
    chat = chat or secret("TELEGRAM_CHAT_ID")
    if not secret("TELEGRAM_BOT_TOKEN") or not chat:
        return "설정 없음"
    body = {"chat_id": chat, "text": text[:LONGEST], "disable_web_page_preview": True}
    status, answer = call("sendMessage", body | ({"parse_mode": "HTML"} if html else {}), post=post)
    return "보냄" if 200 <= status < 300 else f"실패 (HTTP {status})" if status else f"실패 ({answer['problem']})"


def notify(text: str) -> bool:
    return send(text) == "보냄"
