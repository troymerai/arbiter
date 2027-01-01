"""운영자에게 텔레그램으로 알린다. 받는 사람은 .env에 적힌 대화방 하나뿐이다.

토큰이 주소에 들어가므로 주소와 오류 내용을 어디에도 적지 않는다. 회원의 전략 이름이나 글도 보내지 않는다.
"""

from __future__ import annotations

import logging

import httpx

from arbiter.settings import secret

LONGEST = 3500  # 텔레그램의 한 번 길이 제한은 4096자다


def send(text: str, *, post=None) -> str:
    """보내고 결과를 한 단어로 돌려준다. 실패해도 하던 일은 멈추지 않는다."""
    token, chat = secret("TELEGRAM_BOT_TOKEN"), secret("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return "설정 없음"
    logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx는 INFO에서 주소를 통째로 적는다
    try:
        reply = (post or httpx.post)(f"https://api.telegram.org/bot{token}/sendMessage",
                                     json={"chat_id": chat, "text": text[:LONGEST], "disable_web_page_preview": True},
                                     timeout=15)
    except httpx.HTTPError as exc:
        return f"실패 ({type(exc).__name__})"
    return "보냄" if reply.is_success else f"실패 (HTTP {reply.status_code})"


def notify(text: str) -> bool:
    return send(text) == "보냄"
