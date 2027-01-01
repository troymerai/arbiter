"""텔레그램 알림: 토큰이 새지 않고, 실패해도 하던 일을 멈추지 않는다."""

from __future__ import annotations

import logging

import httpx
import pytest

from arbiter import notify

TOKEN = "123456:abcdefghijk"


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    values = {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "42"}
    monkeypatch.setattr(notify, "secret", lambda name: values[name])
    return values


def test_sends_to_the_one_room(caplog, capsys):
    seen = {}

    def post(url, json, timeout):
        seen.update(url=url, **json)
        return httpx.Response(200)

    assert notify.send("가" * 9000, post=post) == "보냄"
    assert seen["chat_id"] == "42" and len(seen["text"]) == notify.LONGEST and TOKEN in seen["url"]


@pytest.mark.parametrize("break_with", [httpx.ConnectError("https://api.telegram.org/bot" + TOKEN), 401])
def test_failure_never_shows_the_token(break_with, caplog, capsys):
    def handler(request):
        if isinstance(break_with, Exception):
            raise break_with
        return httpx.Response(break_with)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    caplog.set_level(logging.DEBUG)
    said = notify.send("시험", post=client.post)
    out = capsys.readouterr()
    assert said.startswith("실패") and TOKEN not in said + caplog.text + out.out + out.err


def test_without_keys_nothing_is_sent(keys):
    keys["TELEGRAM_CHAT_ID"] = ""
    assert notify.send("시험", post=lambda *a, **k: pytest.fail("보내면 안 된다")) == "설정 없음"
    assert notify.notify("시험") is False
