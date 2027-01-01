package com.arbiter.web;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 시장 화면의 쉬운 문장. 제목은 모두 그날 값에서 만든다. */
final class EasyMarket {

    private static final Pattern TREND = Pattern.compile("200일 평균 [\\d,.]+보다 ([\\d.]+)% (높음|낮음)");
    private static final Pattern VOL = Pattern.compile("변동성 연 ([\\d.]+)%, .*중앙값 ([\\d.]+)%보다 (높음|낮음)");
    private static final Pattern SHARE = Pattern.compile("상승 종목 비율은 (\\d+)%에서");
    private static final Pattern TERMS = Pattern.compile("^(개선|둔화) (\\d+)일째");
    private static final Map<String, String> INDEX = Map.of("코스피", "kospi", "코스닥", "kosdaq", "코스피 200", "kospi200");
    private static final Map<String, String> ITEM = Map.of("코스피 추세", "코스피 흐름", "신고가와 신저가", "1년 최고가와 최저가",
            "상승·하락 거래대금", "오른 종목과 내린 종목의 거래", "변동성지수", "예상 변동");

    public record Line(String name, String term, String text, String tone, String at) {
    }

    public record Part(String title, String text, int score) {
    }

    public record Rank(Object id, String name, String verdict, String text, String tone, String at) {
    }

    private EasyMarket() {
    }

    static Map<String, Object> of(Map<String, Object> page, Map<String, Object> flows) {
        Map<String, Object> out = new Say.Box();
        Object today = page.get("as_of");
        out.put("day", Say.day(today));
        state(out, page, today);
        mood(out, map(page.get("mood")), list(page.get("mood_items")));
        List<List<Object>> indexes = rows(page.get("indexes"));
        out.put("indexTitle", indexTitle(move(indexes, "코스피"), move(indexes, "코스닥")));
        breadth(out, rows(page.get("breadth")), list(page.get("changes")), String.valueOf(page.get("breadth_text")));
        List<String> changes = new ArrayList<>(list(page.get("changes")).stream().map(x -> change(String.valueOf(x))).toList());
        if (flows != null) {
            investors(out, rows(map(flows.get("indexes")).get("코스피")));
            list(flows.get("changes")).forEach(x -> changes.add(change(String.valueOf(x))));
            Map<String, String> trends = new LinkedHashMap<>();
            map(flows.get("trends")).forEach((k, v) -> trends.put(String.valueOf(k), trend(String.valueOf(v))));
            out.put("trends", trends);
            out.put("trendNote", Say.soft(String.valueOf(flows.get("trend_note"))));
        }
        out.put("changes", changes);
        out.put("rule", rule(String.valueOf(page.get("state_rule"))));
        out.put("moodMethod", Say.soft(String.valueOf(page.get("mood_method"))));
        strategies(out, page);
        return out;
    }

    /* ---- 코스피의 흐름 ---- */

    private static void state(Map<String, Object> out, Map<String, Object> page, Object today) {
        String state = String.valueOf(page.get("state"));
        boolean up = state.startsWith("상승"), wild = state.endsWith("불안");
        out.put("title", "코스피는 " + (up ? "상승세" : "하락세") + "이고, " + (wild ? "변동이 커요" : "변동은 크지 않아요"));
        int days = (int) Say.number(page.get("state_days"));
        out.put("since", days == 1 ? Say.day(today) + "에 이렇게 바뀌었어요."
                : Say.day(page.get("state_since"), today) + "부터 " + days + "거래일째 이어지고 있어요.");
        List<?> last = (List<?>) list(page.get("trend")).getLast();
        out.put("now", Say.whole(Say.number(last.get(1))));
        out.put("average", Say.whole(Say.number(last.get(2))));
        List<String> reasons = list(page.get("state_reasons")).stream().map(String::valueOf).toList();
        List<Part> why = new ArrayList<>();
        for (String x : reasons) {
            Matcher t = TREND.matcher(x), v = VOL.matcher(x);
            if (t.find()) {
                boolean over = t.group(2).equals("높음");
                String now = "지금 코스피가 최근 200일 평균보다 " + t.group(1) + "% " + (over ? "높아요." : "낮아요.");
                why.add(new Part((up ? "상승세" : "하락세") + "로 보는 이유", over == up ? now : now + " 3거래일 이어지면 "
                        + (up ? "하락세" : "상승세") + "로 바꿔요.", 0));
            } else if (v.find()) {
                why.add(new Part(wild ? "변동이 크다고 보는 이유" : "변동이 크지 않다고 보는 이유",
                        "최근 20일 변동성이 " + v.group(1) + "%예요. " + usual(Say.number(v.group(1)), Say.number(v.group(2)), v.group(2))
                                + (v.group(3).equals("높음") == wild ? "" : " 3거래일 이어지면 바꿔서 봐요."), 1));
            } else {
                why.add(new Part("이유", Say.soft(x), 0));
            }
        }
        out.put("why", why);
    }

    private static String usual(double now, double usual, String text) {
        double times = now / usual;
        String than = Say.josa("평소 " + text + "%", "", "");
        return times >= 3 ? than + "의 세 배가 넘어요." : times >= 2 ? than + "의 두 배가 넘어요."
                : times > 1.05 ? than + "보다 높아요." : times < 0.95 ? than + "보다 낮아요." : than + "와 비슷해요.";
    }

    private static String rule(String text) {
        return Say.soft(text.replace("상승, ", "상승세, ").replace("높으면 불안으로", "높으면 변동이 큰 것으로").replace("중앙값", "평소(2020년 이후의 가운데 값)")
                .replace("국면을 변경합니다", "상태를 바꿉니다"));
    }

    private static String change(String text) {
        return Say.soft(text.replace("시장 국면이", "시장 상태가").replace("코스피 상승 종목 비율은", "코스피에서 오른 종목의 비율은")
                .replace("순매수했습니다", "더 많이 샀습니다").replace("순매도했습니다", "더 많이 팔았습니다"));
    }

    /* ---- 투자 심리 ---- */

    private static void mood(Map<String, Object> out, Map<String, Object> mood, List<?> items) {
        out.put("moodTitle", "투자 심리는 " + switch (String.valueOf(mood.get("text"))) {
            case "극단적 공포" -> "공포에 아주 가까워요";
            case "공포" -> "공포에 가까워요";
            case "탐욕" -> "탐욕에 가까워요";
            case "극단적 탐욕" -> "탐욕에 아주 가까워요";
            default -> "중간이에요";
        });
        out.put("moodItems", items.stream().map(x -> (Map<?, ?>) x).map(x -> {
            String title = String.valueOf(x.get("title"));
            return new Part(ITEM.getOrDefault(title, title), item(title, String.valueOf(x.get("text"))), (int) Say.number(x.get("score")));
        }).toList());
    }

    private static String item(String title, String text) {
        double v = Say.number(text.replaceFirst("^[^+\\-]*(?=[+\\-]\\d)", ""));
        return switch (title) {
            case "코스피 추세" -> v == 0 ? "최근 125일 평균과 같아요" : "최근 125일 평균보다 " + Say.size(v) + "% " + (v > 0 ? "높아요" : "낮아요");
            case "신고가와 신저가" -> Math.abs(v) < 0.05 ? "최고가를 새로 쓴 종목과 최저가를 새로 쓴 종목이 비슷해요"
                    : (v > 0 ? "최고가를" : "최저가를") + " 새로 쓴 종목이 " + (Math.abs(v) < 3 ? "조금 " : "") + "더 많아요 (20일 평균 차이 " + Say.size(v) + "%p)";
            case "상승·하락 거래대금" -> "오른 종목과 내린 종목의 거래대금 차이 " + text.substring(text.lastIndexOf(' ') + 1);
            case "주식과 채권" -> v == 0 ? "최근 20일 동안 주식과 채권의 수익률이 같았어요"
                    : "최근 20일 동안 주식이 채권보다 " + Say.size(v) + "%p " + (v > 0 ? "높았어요" : "낮았어요");
            case "회사채 금리 차이" -> "안전한 회사와 위험한 회사의 금리 차이가 " + text.substring(text.lastIndexOf(' ') + 1) + "예요";
            default -> text;
        };
    }

    /* ---- 지수와 오른 종목 ---- */

    private static double move(List<List<Object>> rows, String name) {
        return rows.stream().filter(x -> x.get(0).equals(name)).mapToDouble(x -> Say.number(x.get(2))).findFirst().orElse(Double.NaN);
    }

    private static String indexTitle(double a, double b) {
        if (Double.isNaN(a) || Double.isNaN(b)) {
            return "코스피와 코스닥이에요";
        }
        if (Math.signum(a) == Math.signum(b)) {
            return "코스피와 코스닥 모두 " + (a > 0 ? "올랐어요" : a < 0 ? "내렸어요" : "그대로예요");
        }
        return "코스피는 " + (a > 0 ? "오르고" : a < 0 ? "내리고" : "그대로고") + ", 코스닥은 " + (b > 0 ? "올랐어요" : b < 0 ? "내렸어요" : "그대로예요");
    }

    private static void breadth(Map<String, Object> out, List<List<Object>> rows, List<?> changes, String text) {
        List<Object> now = rows.getFirst();
        double up = Say.number(now.get(1)), all = up + Say.number(now.get(2)) + Say.number(now.get(3));
        long tenth = Math.round(up / all * 10);
        out.put("breadthTitle", tenth == 0 ? "코스피 종목이 거의 다 내렸어요" : tenth == 10 ? "코스피 종목이 거의 다 올랐어요"
                : "코스피 종목 10개 중 " + tenth + "개가 올랐어요");
        out.put("breadthSub", changes.stream().map(x -> SHARE.matcher(String.valueOf(x))).filter(Matcher::find).findFirst()
                .map(m -> before(Say.number(m.group(1)) / 10)).orElse(out.get("day") + " 하루 동안의 기록이에요."));
        out.put("breadth", rows);
        out.put("breadthText", Say.soft(text.replace("종목의 중앙값", "종목들의 가운데 값").replace("개별 종목", "종목 하나하나")));
    }

    /** 2.7이면 "3개가 안 됐어요", 3.0이면 "3개였어요", 3.3이면 "3개가 조금 넘었어요" */
    private static String before(double tenth) {
        long near = Math.round(tenth);
        String many = "전날에는 10개 중 " + near + "개";
        return near == 0 ? "전날에는 거의 오르지 못했어요." : Math.abs(tenth - near) < 0.05 ? many + "였어요."
                : many + (tenth < near ? "가 안 됐어요." : "가 조금 넘었어요.");
    }

    /* ---- 누가 사고 팔았나 ---- */

    private static void investors(Map<String, Object> out, List<List<Object>> rows) {
        List<Object> day = rows.getFirst();
        List<String> names = List.of("외국인", "기관", "개인");
        double most = names.stream().mapToDouble(x -> Math.abs(Say.eok(day.get(names.indexOf(x) + 1)))).max().orElse(0);
        List<Line> lines = new ArrayList<>();
        for (int i = 0; i < 3; i++) {
            double v = Say.eok(day.get(i + 1));
            lines.add(new Line(names.get(i), i == 1 ? "inst" : null, day.get(i + 1) + " 원", Say.tone(v), Say.axis(v, most)));
        }
        lines.sort(Comparator.comparingDouble(x -> -Say.eok(x.text())));
        out.put("investors", lines.stream().sorted(Comparator.comparingInt((Line x) -> x.tone().equals("up") ? 0 : 1)
                .thenComparingDouble(x -> -Math.abs(Say.eok(x.text())))).toList());
        out.put("investorTitle", investorTitle(lines.stream().filter(x -> x.tone().equals("up")).map(Line::name).toList(),
                lines.reversed().stream().filter(x -> x.tone().equals("down")).map(Line::name).toList()));
    }

    private static String investorTitle(List<String> buy, List<String> sell) {
        if (buy.isEmpty() && sell.isEmpty()) {
            return "산 금액과 판 금액이 같았어요";
        }
        if (sell.isEmpty()) {
            return buy.size() == 3 ? "외국인, 기관, 개인 모두 더 많이 샀어요" : Say.josa(Say.and(buy), "이", "가") + " 더 많이 샀어요";
        }
        if (buy.isEmpty()) {
            return sell.size() == 3 ? "외국인, 기관, 개인 모두 더 많이 팔았어요" : Say.josa(Say.and(sell), "이", "가") + " 더 많이 팔았어요";
        }
        return Say.josa(Say.and(buy), "이", "가") + " 사고, " + Say.josa(Say.and(sell), "은", "는") + " 팔았어요";
    }

    /** "개선 4일째"를 "외국인과 기관이 사는 흐름이 4일째 강해지고 있어요"로 */
    static String trend(String text) {
        Matcher m = TERMS.matcher(text);
        return m.find() ? "외국인과 기관이 사는 흐름이 " + m.group(2) + "일째 " + (m.group(1).equals("개선") ? "강해지고" : "약해지고") + " 있어요." : "";
    }

    /* ---- 지금 같은 시장에서의 전략 ---- */

    private static void strategies(Map<String, Object> out, Map<String, Object> page) {
        List<Map<String, Object>> all = list(page.get("strategies")).stream().map(EasyMarket::map).toList();
        List<Rank> ranks = new ArrayList<>();
        List<Object> known = all.stream().map(x -> list(x.get("cells")).getFirst()).filter(x -> !Double.isNaN(Say.number(x))).map(x -> (Object) x).toList();
        double most = known.stream().mapToDouble(x -> Math.abs(Say.number(x))).max().orElse(0);
        for (Map<String, Object> x : all) {
            String cell = String.valueOf(list(x.get("cells")).getFirst());
            double v = Say.number(cell);
            ranks.add(new Rank(x.get("strategy_id"), String.valueOf(x.get("name")), String.valueOf(x.get("verdict")), Double.isNaN(v) ? "자료 없음" : cell,
                    Say.tone(v), Say.axis(Double.isNaN(v) ? 0 : v, most)));
        }
        long better = known.stream().filter(x -> Say.number(x) > 0).count();
        out.put("strategyTitle", "지금 같은 시장에서는 " + (better == 0 ? "평균보다 나은 전략이 없었어요"
                : better == all.size() ? "전략 " + all.size() + "개가 모두 평균보다 나았어요" : "전략 " + all.size() + "개 중 " + better + "개가 평균보다 나았어요"));
        String state = String.valueOf(page.get("state"));
        out.put("strategySub", page.get("strategies_period") + " 중 코스피가 " + (state.startsWith("상승") ? "상승세" : "하락세") + "이고 변동이 "
                + (state.endsWith("불안") ? "컸던" : "크지 않았던") + " " + Say.whole(Say.number(list(page.get("state_counts")).getFirst()))
                + "일의 기록이에요. 평균과 비교한 1년 수익 차이예요.");
        out.put("ranks", ranks);
        out.put("states", list(page.get("states")).stream().map(x -> name(String.valueOf(x))).toList());
    }

    private static String name(String state) {
        return (state.startsWith("상승") ? "상승세" : "하락세") + ", " + (state.endsWith("불안") ? "변동 큼" : "변동 작음");
    }

    /* ---- JSON 읽기 ---- */

    @SuppressWarnings("unchecked")
    static Map<String, Object> map(Object x) {
        return x == null ? Map.of() : (Map<String, Object>) x;
    }

    static List<?> list(Object x) {
        return Objects.requireNonNullElse((List<?>) x, List.of());
    }

    @SuppressWarnings("unchecked")
    static List<List<Object>> rows(Object x) {
        return x == null ? List.of() : (List<List<Object>>) x;
    }
}
