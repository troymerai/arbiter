"""보여 줄 때만 바꾸는 말. 웹의 WordingTest와 같은 보기를 쓴다."""

import json

from arbiter.settings import REPO
from arbiter.wording import say, say_all

SEEN = {
    "초과 성과가 비교 기준을 앞섰다": "초과수익이 벤치마크를 앞섰다",
    "비교 기준이 내린 달의 초과 성과는 -1.4%p다": "벤치마크가 내린 달의 초과수익은 -1.4%p다",
    "기간 뒤 절반에 비교 기준보다 더 불어난 정도는 +3.6%": "후반 누적 초과수익률은 +3.6%",
    "검사 결과가 의심스러움으로 나왔다": "검사 결과가 주의로 나왔다",
    "봉인 구간(2026년)은 아직 열지 않았다": "최종 검증 기간(2026년)은 아직 확인하지 않음",
    "자산을 10.03번 갈아타고": "자산을 10.03번 교체하고",
}


def test_particles_follow_the_new_word():
    assert {old: say(old) for old in SEEN} == SEEN


def test_numbers_and_shape_stay():
    page = {"reasons": ["관문 3개, 값 -2.45%"], "years": [("2024", "1.0%")], "draft": True}
    assert say_all(page) == {"reasons": ["심사 기준 3개, 값 -2.45%"], "years": [["2024", "1.0%"]], "draft": True}


def test_no_new_word_is_changed_again():
    """목록의 새 말에 옛 말이 남아 있으면 두 번 바뀌거나 어색한 말이 그대로 보인다."""
    pairs = json.loads((REPO / "contracts" / "words.json").read_text(encoding="utf-8"))
    assert [(old, new) for old, new in pairs if say(new) != new] == []
    assert len({old for old, _ in pairs}) == len(pairs)
