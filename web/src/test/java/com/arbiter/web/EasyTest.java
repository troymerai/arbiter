package com.arbiter.web;

import org.junit.jupiter.api.Test;
import org.springframework.core.io.ClassPathResource;
import tools.jackson.databind.json.JsonMapper;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

/** 쉬운 문장은 값이 바뀌면 함께 바뀌어야 한다. */
class EasyTest {

    private static final List<String> GATES = List.of("최소 표본", "비용을 뺀 성과", "시도 횟수 보정", "파라미터 이웃", "단순 버전 비교",
            "시기 쏠림", "반박 해소", "봉인 구간");

    @SuppressWarnings("unchecked")
    private static Map<String, Object> fake(String name) throws Exception {
        return JsonMapper.shared().readValue(new ClassPathResource("examples/" + name + ".fake.json")
                .getContentAsString(StandardCharsets.UTF_8), HashMap.class);
    }

    /** 그 관문에서만 걸린 보고서를 지어낸다. */
    private static Map<String, Object> report(String verdict, String failed, String cost) throws Exception {
        Map<String, Object> page = fake("report-page");
        List<Map<String, Object>> gates = new ArrayList<>();
        for (String g : GATES) {
            String state = g.equals(failed) ? verdict.equals("reject") ? "bad" : "warn" : g.equals("봉인 구간") ? "none" : "good";
            String text = switch (g) {
                case "최소 표본" -> "매매 284건, 4개 연도에서 발생";
                case "비용을 뺀 성과" -> "연 초과 성과: 기본 비용 " + cost;
                case "시도 횟수 보정" -> "같은 계열의 첫 시도라 횟수로 깎은 것은 없음. 값 89.9%, 기준 95%";
                case "파라미터 이웃" -> "이웃 2개 가운데 초과 성과가 플러스인 비율. 값 50%, 기준 70%";
                default -> "값 +1.0%, 기준 +0.0%";
            };
            gates.add(Map.of("title", g, "state", state, "mark", "", "text", text, "note", ""));
        }
        page.put("verdict", verdict);
        page.put("gates", gates);
        return page;
    }

    private static String title(String verdict, String failed, String cost) throws Exception {
        return String.valueOf(EasyReport.of(report(verdict, failed, cost)).get("title"));
    }

    @Test
    void 판결의_제목은_걸린_관문과_성과를_따른다() throws Exception {
        String much = "+11.16%, 비용 2배 +10.10%", little = "+1.48%, 비용 2배 -2.45%", less = "-5.90%, 비용 2배 -7.90%";
        assertThat(title("pass", "", much)).isEqualTo("평균보다 꾸준히 나았어요");
        assertThat(title("hold", "최소 표본", much)).isEqualTo("사고판 횟수가 적어서 아직 판단하기 일러요");
        assertThat(title("hold", "시도 횟수 보정", much)).isEqualTo("평균보다 많이 벌었지만, 운이었을 수 있어요");
        assertThat(title("hold", "시도 횟수 보정", little)).isEqualTo("평균보다 조금 더 벌었지만, 운이었을 수 있어요");
        assertThat(title("hold", "시도 횟수 보정", less)).isEqualTo("운이 아니라고 말하기에는 부족해요");
        assertThat(title("hold", "시기 쏠림", much)).isEqualTo("평균보다 많이 벌었지만, 한 해 덕분이었을 수 있어요");
        assertThat(title("reject", "비용을 뺀 성과", little)).isEqualTo("비용이 조금만 더 들어도 평균보다 못해요");
        assertThat(title("reject", "비용을 뺀 성과", less)).isEqualTo("평균보다 못 벌었어요");
        assertThat(title("reject", "파라미터 이웃", much)).isEqualTo("숫자를 조금만 바꿔도 결과가 나빠져요");
        assertThat(title("reject", "봉인 구간", much)).isEqualTo("처음 보는 기간에는 평균보다 못했어요");
    }

    @Test
    void 자료에_없는_문장은_비워_두고_화면을_막지_않는다() throws Exception {
        Map<String, Object> page = report("hold", "반박 해소", "모양이 다른 글");
        for (String key : List.of("years", "checks", "rebuttals", "flip_conditions", "equity")) {
            page.put(key, List.of());
        }
        Map<String, Object> say = EasyReport.of(page);
        assertThat(say.get("title")).isEqualTo("풀리지 않은 의문이 남았어요");
        assertThat(say.get("mine")).isNull();
        assertThat(say.get("없는 문장")).isNull();
    }

    @Test
    void 시장의_제목은_네_가지_상태를_따른다() throws Exception {
        Map<String, Object> page = fake("market-page");
        Map<String, String> want = Map.of("상승·안정", "코스피는 상승세이고, 변동은 크지 않아요", "상승·불안", "코스피는 상승세이고, 변동이 커요",
                "하락·안정", "코스피는 하락세이고, 변동은 크지 않아요", "하락·불안", "코스피는 하락세이고, 변동이 커요");
        want.forEach((state, title) -> {
            page.put("state", state);
            assertThat(EasyMarket.of(page, null).get("title")).isEqualTo(title);
        });
    }

    @Test
    void 말끝은_해요로_바꾸고_숫자는_그대로_둔다() {
        Map.of("국면이 바뀌었습니다.", "국면이 바뀌었어요.", "변동이 큰 것으로 봅니다.", "변동이 큰 것으로 봐요.", "한도는 25%입니다.", "한도는 25%예요.",
                "참고용입니다.", "참고용이에요.", "달라질 수 있습니다.", "달라질 수 있어요.", "성과가 아닙니다.", "성과가 아니에요.", "다시 검사합니다.", "다시 검사해요.")
                .forEach((old, now) -> assertThat(Say.soft(old)).isEqualTo(now));
        Map.of("순위를 매긴다", "순위를 매겨요", "30종목으로 바꾼다", "30종목으로 바꿔요", "종가 기준이다", "종가 기준이에요", "뉴스는 읽을 수 없다.", "뉴스는 읽을 수 없어요.",
                "모르는 말끝이 굽는다", "모르는 말끝이 굽는다").forEach((old, now) -> assertThat(Say.plain(old)).isEqualTo(now));
        assertThat(Say.signed(0.04, "%p")).isEqualTo("0.0%p");
        assertThat(Say.eok("+1.35조")).isEqualTo(13500);
    }
}
