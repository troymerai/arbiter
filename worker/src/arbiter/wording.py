"""저장해 둔 글을 사람에게 보일 말로 바꾼다. 고칠 말의 목록은 contracts/words.json 하나이고 웹도 같은 것을 읽는다.

기록장은 고칠 수 없으므로 보여 줄 때만 바꾼다. 숫자는 건드리지 않는다.
"""

from __future__ import annotations

import json
import re
from functools import cache

from arbiter.settings import REPO

PARTICLE = {x: pair for pair in (("은", "는"), ("이", "가"), ("을", "를"), ("과", "와"), ("으로", "로")) for x in pair}


@cache
def _swaps() -> list[tuple[re.Pattern, str]]:
    pairs = json.loads((REPO / "contracts" / "words.json").read_text(encoding="utf-8"))
    return [(re.compile(re.escape(a) + r"(?:(은|는|이|가|을|를|과|와|으로|로)(?![가-힣]))?"), b) for a, b in pairs]


def _with(word: str, particle: str | None) -> str:
    """조사를 새 말의 받침에 맞춘다. 받침이 ㄹ이면 "으로"가 아니라 "로"다."""
    if not particle or not word:
        return word + (particle or "")
    closed, open_ = PARTICLE[particle]
    ending = (ord(word[-1]) - 0xAC00) % 28 if "가" <= word[-1] <= "힣" else 0
    return word + (open_ if ending == 0 or (closed == "으로" and ending == 8) else closed)


def say(text: str) -> str:
    for old, new in _swaps():
        text = old.sub(lambda m, new=new: _with(new, m[1]), text)
    return text


def say_all(value):
    """목록과 사전 안의 글까지 바꾼다."""
    if isinstance(value, str):
        return say(value)
    if isinstance(value, dict):
        return {k: say_all(v) for k, v in value.items()}
    return [say_all(v) for v in value] if isinstance(value, list | tuple) else value
