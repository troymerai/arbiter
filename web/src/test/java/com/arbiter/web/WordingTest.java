package com.arbiter.web;

import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

/** 작업 서버의 test_wording.py와 같은 보기를 쓴다. */
class WordingTest {

    private static final Map<String, String> SEEN = Map.of(
            "초과 성과가 비교 기준을 앞섰다", "초과수익이 벤치마크를 앞섰다",
            "비교 기준이 내린 달의 초과 성과는 -1.4%p다", "벤치마크가 내린 달의 초과수익은 -1.4%p다",
            "기간 뒤 절반에 비교 기준보다 더 불어난 정도는 +3.6%", "후반 누적 초과수익률은 +3.6%",
            "검사 결과가 의심스러움으로 나왔다", "검사 결과가 주의로 나왔다",
            "봉인 구간(2026년)은 아직 열지 않았다", "최종 검증 기간(2026년)은 아직 확인하지 않음",
            "자산을 10.03번 갈아타고", "자산을 10.03번 교체하고");

    private final Wording wording = new Wording(new JsonMapper());

    WordingTest() throws Exception {
    }

    @Test
    void 조사는_새_말의_받침을_따른다() {
        SEEN.forEach((old, now) -> assertThat(wording.say(old)).isEqualTo(now));
    }

    @Test
    void 이름과_적은_글과_규칙_명세는_쓴_그대로_둔다() {
        Map<String, Object> page = Map.of("name", "관문", "original_text", "관문", "spec", Map.of("x", "관문"),
                "gates", List.of(Map.of("title", "관문", "mark", "넘음")), "draft", true);
        assertThat(wording.sayAll(page)).isEqualTo(Map.of("name", "관문", "original_text", "관문", "spec", Map.of("x", "관문"),
                "gates", List.of(Map.of("title", "심사 기준", "mark", "충족")), "draft", true));
    }
}
