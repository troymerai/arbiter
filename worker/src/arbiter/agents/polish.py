"""보고서 문장 다듬기. 모델이 자주 틀리는 조사, 문체, 딱지 같은 머리말을 코드가 고친다. 뜻은 건드리지 않는다."""

from __future__ import annotations

import re

STANDS = r"(?=[\s,.!?)'\"”’]|$|만|도)"
# 숫자를 읽었을 때 받침이 있는 끝자리: 영, 일, 삼, 육, 칠, 팔. %는 "퍼센트", %p는 "퍼센트포인트"라 받침이 없다
CLOSED, RIEUL = set("013678"), set("178")
PAIRS = {"은": "은는", "는": "은는", "이": "이가", "가": "이가", "을": "을를", "를": "을를", "과": "과와", "와": "과와"}
AFTER_NUMBER = re.compile(rf"(\d%p|\d%|\d)(으로|로|은|는|이|가|을|를|과|와){STANDS}")
AFTER_NUMBER_RO = re.compile(r"(\d%p|\d%|\d)(으로|로)(?=는|써|서|부터|까지)")
IS_PERCENT = re.compile(r"(%p?)이(?=라(?:[\s,.!?)]|$|서))")  # "포인트이라"가 아니라 "포인트라"
IS = re.compile(r"(\d)(다|고|며|지만|므로|라서|라|였다|였고|였으며)(?=[\s,.!?)]|$)")
WAS = {"였다": "이었다", "였고": "이었고", "였으며": "이었으며"}


def particles(text: str) -> str:
    def pick(m: re.Match) -> str:
        end, word = m[1], m[2]
        closed = end in CLOSED
        if word in ("으로", "로"):
            return end + ("으로" if closed and end not in RIEUL else "로")
        return end + PAIRS[word][0 if closed else 1]

    text = AFTER_NUMBER_RO.sub(pick, AFTER_NUMBER.sub(pick, text))
    text = IS_PERCENT.sub(r"\1", text)
    text = IS.sub(lambda m: m[1] + (WAS.get(m[2], "이" + m[2]) if m[1] in CLOSED else m[2]), text)
    return re.sub(r"(\d) (?=(?:종목|거래일|건|번|배|개|년)(?![가-힣]*수))", r"\1", text)


ADJECTIVE = re.compile(r"(?:높|낮|작|많|적|같|좋|짧|없|싶|옳|넓|좁|깊|얕|괜찮|어렵|쉽|가깝|무겁|가볍|아니|다르|크|나쁘|느리|"
                       r"빠르|(?:비슷|부족|충분|불리|유리|필요|약|강|뚜렷|확실|분명|가능|심|과|일정|동일|중요|취약|미미|불안|위험|단순|또렷)하)$")
VERB_I = re.compile(r"(?:보|움직|쌓|줄|기울|섞|쓰|높|모|묶|덮|깎|놓|꺾)이$")  # 이름씨 뒤의 "이다"가 아니라 움직씨인 것


def _plain_ending(m: re.Match) -> str:
    """"-습니다", "-ㅂ니다"를 "-다"로 바꾼다."""
    before, tail = m[1], m[2]
    if tail == "습니다":
        last = (ord(before[-1]) - 0xAC00) % 28 if "가" <= before[-1] <= "힣" else 0
        if last == 20 or ADJECTIVE.search(before):  # 받침 ㅆ: 있다, 했다
            return before + "다"
        if before.endswith("지 않"):
            return before + ("다" if ADJECTIVE.search(before[: -len("지 않")]) else "는다")
        return before + "는다"
    stem = before[:-1] + chr(ord(before[-1]) - 17)  # 받침 ㅂ을 뗀다
    if ADJECTIVE.search(stem) or (stem.endswith("이") and not VERB_I.search(stem)):
        return stem + "다"
    return stem[:-1] + chr(ord(stem[-1]) + 4) + "다"  # 받침 ㄴ을 붙인다


ENDING = re.compile(r"((?:[가-힣]+지 )?[가-힣]+?)(습니다|니다)(?=[\s,.!?)'\"”’]|$)")


def plain_style(text: str) -> str:
    def swap(m: re.Match) -> str:
        if m[2] == "니다" and (ord(m[1][-1]) - 0xAC00) % 28 != 17:  # ㅂ 받침이 아니면 "-습니다"가 아니다
            return m[0]
        return _plain_ending(m)

    return ENDING.sub(swap, text)


ORDER = re.compile(r"^(?:첫째|둘째|셋째|넷째|다섯째|첫 번째|두 번째|세 번째|네 번째)(?:로|는)?,\s*")
VERDICT_LABEL = re.compile(r"^(?:(?:판정|판결|결론)\s*[:은]?\s*)?(?:판단 보류|보류|기각|통과)\s*(?:[—–:]|-\s)\s*")
LABEL = re.compile(r"^[^.:?!{}]{1,40}:\s+(?=\S)")


def no_labels(text: str) -> str:
    """"기각 — ", "첫째, ", "비용 관문을 넘지 못함 (기각): "처럼 문장이 아닌 머리말을 뗀다."""
    short = LABEL.sub("", VERDICT_LABEL.sub("", ORDER.sub("", text.strip())))
    return re.sub(r"\s*[—–]\s*", ", ", short if len(short) > 15 else text)


QUOTED = re.compile(r"""(['"‘“])([^'"‘’“”]{6,}?)(['"’”])""")


def honest_quotes(text: str, *sources: str) -> str:
    """원문에 없는 말을 따옴표로 옮겼으면 따옴표를 뗀다. 남의 글을 고쳐 놓고 그대로 옮긴 것처럼 보이지 않게 한다."""
    def squeeze(t: str) -> str:
        return re.sub(r"\s+", "", t).rstrip(".")

    known = squeeze(" ".join(sources))
    return QUOTED.sub(lambda m: m[0] if squeeze(m[2]) in known else m[2], text)


# 1차 보고서에서 거듭 나온 틀린 낱말
WORDS = {"예언한 증상": "예상한 증상", "예언한 대로": "예상한 대로", "예측한 증상": "예상한 증상", "이건 ": "이것은 ",
         "예상한대로": "예상한 대로", "에서만 기대": "에만 기대"}
# "…거의 없다는 나타나지 않았다", "…몰린다는 사실로 확인됐다"처럼 이름씨가 빠진 자리
MISSING = [(re.compile(r"다는 (?=(?:나타나|보이)지 않|(?:그대로 )?(?:나타났|드러났))"), "다는 증상은 "),
           (re.compile(r"다는 (?=(?:사실로|아닌 것으로) (?:확인|드러))"), "다는 의심은 "),
           (re.compile(r"(?<=[가-힣]다) (?=(?:부분|점|의심|증상|사실)(?:은|는|이|을|도|만) )"), "는 ")]
PAST = re.compile(r"([가-힣])는다")  # "고쳤는다", "있는다"


def polish(text: str) -> str:
    for wrong, right in WORDS.items():
        text = text.replace(wrong, right)
    text = PAST.sub(lambda m: m[1] + ("다" if (ord(m[1]) - 0xAC00) % 28 == 20 else "는다"), text)  # 20은 받침 ㅆ
    for missing, whole in MISSING:
        text = missing.sub(whole, text)
    return particles(plain_style(no_labels(text)))
