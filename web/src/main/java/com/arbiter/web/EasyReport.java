package com.arbiter.web;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

/**
 * 판결 보고서의 쉬운 문장. 작업 서버가 적은 글자에서 숫자를 읽어 만든다. 아는 모양이 아니면 저장된 글을 그대로 쓴다.
 * 저장된 글은 모두 옆 창에 남긴다.
 */
final class EasyReport {

    private static final Pattern VALUE = Pattern.compile("값 ([-+]?[\\d,.]+)");
    private static final Pattern SAMPLE = Pattern.compile("매매 ([\\d,]+)건, (\\d+)개 연도");
    private static final Pattern COST = Pattern.compile("기본 비용 ([-+][\\d.]+)%, 비용 2배 ([-+][\\d.]+)%");
    private static final Pattern TRIALS = Pattern.compile("시도 (\\d+)번");
    private static final Pattern NEIGHBORS = Pattern.compile("이웃 (\\d+)개");
    private static final Pattern LEFT = Pattern.compile("풀리지 않은 반박 (\\d+)개");
    private static final Pattern BEST = Pattern.compile("(\\d{4})년을 뺀");
    private static final Pattern WEAK = Pattern.compile("^(.*?) \\((결과를 .*?) 나온 반박\\)$");

    /** 검사 하나. state는 good, warn, bad, none이다. */
    public record Check(String state, String question, String answer, String about, String name, String raw) {
        public String mark() {
            return state.equals("good") ? "넘음" : state.equals("none") ? "확인 전" : "못 넘음";
        }
    }

    public record Bar(String name, String text, String tone, String at) {
    }

    /** 이유 카드 하나. 막대 둘이거나, 기준까지 얼마나 남았는지를 보인다. */
    public record Reason(String title, String text, List<Bar> bars, String label, String value, String width, String mark, String goal) {
    }

    public record Doubt(String question, String answer, String state, String claim, String finding, String note) {
        public String mark() {
            return state.equals("bad") ? "맞는 지적" : state.equals("good") ? "문제없음" : "아직 몰라요";
        }
    }

    public record Flip(String title, String text) {
    }

    public record Year(String year, String text, String tone, String bar, String label) {
    }

    private record Seen(String title, String state, String text, String note) {
    }

    private final Map<String, Object> page;
    private final String verdict;
    private final List<Seen> gates;
    private final List<Seen> checks;
    private final List<List<Object>> equity;
    private final double base;      // 기본 비용으로 평균보다 얼마나 더 벌었나(연 %p)
    private final double doubled;   // 비용을 두 배로 잡았을 때

    private EasyReport(Map<String, Object> page) {
        this.page = page;
        this.verdict = String.valueOf(page.get("verdict"));
        this.gates = seen(page.get("gates"));
        this.checks = seen(page.get("checks"));
        this.equity = EasyMarket.rows(page.get("equity"));
        double[] cost = {Double.NaN, Double.NaN};
        gates.stream().map(x -> COST.matcher(x.text())).filter(Matcher::find).findFirst().ifPresent(m -> {
            cost[0] = Double.parseDouble(m.group(1));
            cost[1] = Double.parseDouble(m.group(2));
        });
        this.base = cost[0];
        this.doubled = cost[1];
    }

    static Map<String, Object> of(Map<String, Object> page) {
        return new EasyReport(page).build();
    }

    private static List<Seen> seen(Object rows) {
        return EasyMarket.list(rows).stream().map(EasyMarket::map).map(x -> new Seen(text(x, "title"), text(x, "state"), text(x, "text"), text(x, "note"))).toList();
    }

    private static String text(Map<String, Object> row, String key) {
        return row.get(key) == null ? "" : String.valueOf(row.get(key));
    }

    private Map<String, Object> build() {
        Map<String, Object> out = new Say.Box();
        List<Check> all = gates.stream().map(this::check).toList();
        long good = all.stream().filter(x -> x.state().equals("good")).count(), waiting = all.stream().filter(x -> x.state().equals("none")).count();
        long failed = all.size() - good - waiting;
        out.put("title", title());
        out.put("lead", lead(all.size(), failed, waiting));
        out.put("bench", bench());
        out.put("checks", all);
        out.put("checkTitle", good == all.size() ? "검사 " + all.size() + "가지를 모두 넘었어요" : good == 0 ? "검사 " + all.size() + "가지 중 넘은 것이 아직 없어요" : "검사 " + all.size() + "가지 중 " + good + "가지를 넘었어요");
        out.put("pips", Stream.concat(all.stream().filter(x -> x.state().equals("good")), Stream.concat(all.stream().filter(x -> !"good none".contains(x.state())),
                all.stream().filter(x -> x.state().equals("none")))).map(x -> x.state().equals("bad") ? "warn" : x.state()).toList());
        List<Reason> reasons = reasons();
        out.put("reasons", reasons);
        out.put("reasonTitle", switch (verdict) {
            case "pass" -> "통과한 이유";
            case "hold" -> "보류한 이유";
            default -> "기각한 이유";
        } + (reasons.size() > 1 ? " " + reasons.size() + "가지" : ""));
        out.put("reasonSpan", reasons.size() == 1 ? "c12" : reasons.size() == 2 ? "c6" : "c4");
        money(out);
        years(out);
        doubts(out);
        List<Flip> flips = flips(out);
        out.put("flips", flips);
        out.put("flipTitle", flips.size() == 1 ? "이것을 채우면 통과로 바뀔 수 있어요" : flips.size() + "가지를 모두 채우면 통과로 바뀔 수 있어요");
        out.put("extra", checks.stream().map(x -> new Check(x.state(), question(x.title()), answer(x).isEmpty() ? soft(x.text()) : answer(x),
                "", x.title(), x.note())).toList());
        long fine = checks.stream().filter(x -> x.state().equals("good")).count(), warn = checks.stream().filter(x -> "warn bad".contains(x.state())).count();
        long unknown = checks.size() - fine - warn;
        out.put("extraText", Stream.of(fine > 0 ? fine + "가지 이상 없음" : "", warn > 0 ? warn + "가지 주의" : "", unknown > 0 ? unknown + "가지 알 수 없음" : "")
                .filter(x -> !x.isEmpty()).reduce((a, b) -> a + ", " + b).orElse(""));
        return out;
    }

    /* ---- 맨 위의 결론 ---- */

    private boolean failed(String gate) {
        return gates.stream().anyMatch(x -> x.title().equals(gate) && "warn bad".contains(x.state()));
    }

    private boolean rejected(String gate) {
        return gates.stream().anyMatch(x -> x.title().equals(gate) && x.state().equals("bad"));
    }

    private String title() {
        if (verdict.equals("pass")) {
            return "평균보다 꾸준히 나았어요";
        }
        if (verdict.equals("reject")) {
            return rejected("봉인 구간") ? "처음 보는 기간에는 평균보다 못했어요"
                    : rejected("비용을 뺀 성과") ? base > 0 ? "비용이 조금만 더 들어도 평균보다 못해요" : "평균보다 못 벌었어요"
                    : rejected("파라미터 이웃") ? "숫자를 조금만 바꿔도 결과가 나빠져요"
                    : rejected("시도 횟수 보정") ? "운이 아니라고 말하기 어려워요"
                    : rejected("최소 표본") ? "사고판 횟수가 너무 적어요" : "꼭 넘어야 하는 검사에서 떨어졌어요";
        }
        String earned = base >= 3 ? "평균보다 많이 벌었지만, " : base > 0 ? "평균보다 조금 더 벌었지만, " : "";
        return failed("최소 표본") ? "사고판 횟수가 적어서 아직 판단하기 일러요"
                : failed("시도 횟수 보정") ? earned.isEmpty() ? "운이 아니라고 말하기에는 부족해요" : earned + "운이었을 수 있어요"
                : failed("시기 쏠림") ? earned.isEmpty() ? "한 해 덕분에 좋아 보였을 수 있어요" : earned + "한 해 덕분이었을 수 있어요"
                : failed("단순 버전 비교") ? "규칙을 단순하게 하면 평균보다 못해요"
                : failed("규칙을 정한 때") ? earned + "과거에 맞춘 규칙일 수 있어요"
                : failed("반박 해소") ? earned + "풀리지 않은 의문이 남았어요" : "판단하기에 아직 부족해요";
    }

    private String lead(int all, long failed, long waiting) {
        return switch (verdict) {
            case "pass" -> waiting > 0 ? "검사 " + all + "가지 중 " + (all - waiting) + "가지를 넘었고, 2026년 기록으로 확인하는 일만 남았어요."
                    : "검사 " + all + "가지를 모두 넘었어요. 앞으로도 그럴 거라는 뜻은 아니에요.";
            case "hold" -> "는 통과도 기각도 아니에요. 검사 " + all + "가지 중 " + failed + "가지를 넘지 못해서 판정을 미뤘어요.";
            default -> "은 꼭 넘어야 하는 검사에서 떨어졌다는 뜻이에요. 검사 " + all + "가지 중 " + failed + "가지를 넘지 못했어요.";
        };
    }

    /** 무엇과 견주었나. 규칙의 대상 줄에서 읽는다. */
    private String bench() {
        String target = EasyMarket.list(page.get("rule")).stream().map(String::valueOf).filter(x -> x.startsWith("대상")).findFirst().orElse("");
        Matcher m = Pattern.compile("시가총액이 큰 (\\d+)종목").matcher(target);
        return target.contains("업종 ETF") ? "업종 ETF 평균" : target.contains("ETF") && m.find() ? "후보 ETF " + m.group(1) + "개 평균"
                : m.reset().find() ? "후보 " + m.group(1) + "종목 평균" : "비교한 평균";
    }

    /* ---- 검사 여덟 가지 ---- */

    private static double value(String text) {
        Matcher m = VALUE.matcher(text);
        return m.find() ? Say.number(m.group(1)) : Double.NaN;
    }

    private static String than(double v, String unit) {
        return "평균보다 " + unit + Say.size(v) + "%p " + (v >= 0 ? "높았어요" : "낮았어요");
    }

    private Check check(Seen g) {
        String t = g.text();
        double v = value(t);
        Matcher m;
        return switch (g.title()) {
            case "최소 표본" -> {
                m = SAMPLE.matcher(t);
                yield m.find() ? row(g, "충분히 많이 시험했나요?", m.group(2) + "년 동안 " + m.group(1) + "번 사고팔았어요",
                        "사고판 횟수가 100번 이상이고 4개 연도에 걸쳐 있어야 해요. 이 전략은 " + m.group(1) + "번, " + m.group(2) + "개 연도예요.") : plain(g, "충분히 많이 시험했나요?");
            }
            case "비용을 뺀 성과" -> Double.isNaN(base) ? plain(g, "세금과 수수료를 빼도 남나요?") : row(g, "세금과 수수료를 빼도 남나요?",
                    base > 0 && doubled <= 0 ? "비용을 두 배로 잡으면 평균보다 연 " + Say.size(doubled) + "%p 낮아요" : than(base, "연 "),
                    "이 전략은 " + than(base, "연 ") + ". 비용을 두 배로 " + (doubled > 0 ? "잡아도 " : "잡으면 ") + than(doubled, "연 ") + ". 비용을 두 배로 잡아도 평균보다 나아야 해요.");
            case "시도 횟수 보정" -> {
                m = TRIALS.matcher(t);
                yield row(g, "운이 아니라고 볼 수 있나요?", "운이 아닐 확률이 " + one(v) + "%예요", "비슷한 전략을 여러 번 시험하면 하나쯤은 우연히 좋아 보여요. 그래서 "
                        + (m.find() ? "시험한 횟수(" + m.group(1) + "번)를 반영해 확률을 낮춰 잡고, " : "시험한 횟수가 늘면 확률을 낮춰 잡아요. 이 전략은 처음 시험한 것이라 낮추지 않았고, ") + "95%를 넘어야 통과로 봐요.");
            }
            case "파라미터 이웃" -> {
                m = NEIGHBORS.matcher(t);
                int all = m.find() ? Integer.parseInt(m.group(1)) : 0, win = (int) Math.round(all * v / 100);
                yield row(g, "숫자를 조금 바꿔도 비슷한가요?", all == 0 ? soft(t) : neighbors(all, win),
                        "규칙의 숫자를 조금 바꾼 " + all + "개 중 70% 이상이 평균보다 나아야 해요. 이 전략은 " + all + "개 중 " + win + "개가 나았어요.");
            }
            case "단순 버전 비교" -> row(g, "규칙을 단순하게 해도 나은가요?", than(v, "연 "), "추가 조건을 모두 뺀 핵심 규칙만으로도 평균보다 나은지 봐요.");
            case "시기 쏠림" -> {
                m = BEST.matcher(t);
                String year = m.find() ? m.group(1) + "년" : "가장 좋았던 해";
                yield row(g, "한 해 덕분만은 아닌가요?", v > 0 ? "가장 좋았던 해를 빼도 " + Say.size(v) + "% 더 불었어요" : "가장 좋았던 해를 빼면 " + Say.size(v) + "% 덜 불었어요",
                        "평균과의 차이를 비율로 계산하면 " + Say.josa(year, "이", "가") + " 가장 컸어요. " + Say.josa(year, "을", "를") + " 빼고 나머지 기간만 보면 평균보다 "
                                + Say.size(v) + "% " + (v > 0 ? "더" : "덜") + " 불었어요.");
            }
            case "반박 해소" -> {
                m = LEFT.matcher(t);
                int left = m.find() ? Integer.parseInt(m.group(1)) : 0, all = EasyMarket.list(page.get("rebuttals")).size();
                yield row(g, "AI의 반박이 모두 풀렸나요?", left == 0 ? "반박을 모두 확인했고 문제가 없었어요" : (all > left ? all + "가지 중 " + left + "가지가 남았어요" : left + "가지가 모두 남았어요"),
                        "AI가 이 전략의 약점을 찾아 반박하고, 숫자로 하나씩 확인해요. 맞는 지적이 하나라도 남으면 통과할 수 없어요.");
            }
            case "봉인 구간" -> row(g, "처음 보는 기간에도 통하나요?", g.state().equals("none") ? "마지막에 2026년 기록으로 확인해요"
                            : Double.isNaN(v) ? g.state().equals("good") ? "2026년 기록에서도 평균보다 나았어요" : "2026년 기록에서는 평균보다 못했어요" : "2026년에는 " + than(v, "연 "),
                    g.state().equals("none") ? "2026년 기록은 아직 열지 않았어요. 미리 보면 결과에 맞춰 규칙을 고칠 수 있어서 마지막까지 남겨 둬요."
                            : "규칙을 정할 때 한 번도 보지 않은 2026년 기록으로 마지막에 확인했어요.");
            case "규칙을 정한 때" -> row(g, "결과를 보기 전에 정한 규칙인가요?", "과거 결과를 보고 고친 규칙이에요",
                    "과거에 맞춰 고친 규칙은 좋은 결과가 나와도 우연일 수 있어요. 그래서 결과가 좋아도 보류까지만 받을 수 있어요.");
            default -> plain(g, g.title());
        };
    }

    private static String neighbors(int all, int win) {
        return win == all ? "비슷한 규칙 " + all + "개도 모두 나았어요" : win == 0 ? "비슷한 규칙 " + all + "개가 모두 평균보다 못했어요"
                : "비슷한 규칙 " + all + "개 중 " + win + "개" + (win * 10 >= all * 7 ? "가" : "만") + " 나았어요";
    }

    private static Check row(Seen g, String question, String answer, String about) {
        return new Check(g.state(), question, answer, about, g.title(), g.text());
    }

    private static Check plain(Seen g, String question) {
        return row(g, question, soft(g.text()), soft(g.text()));
    }

    private static String one(double v) {
        return v == Math.rint(v) ? Say.whole(v) : Say.size(v);
    }

    private static String soft(String text) {
        return Say.soft(text);
    }

    /* ---- 추가 검사 ---- */

    private static String question(String title) {
        return title.startsWith("신호를 하루") ? "하루 늦게 사도 평균보다 나은가요?"
                : title.startsWith("오른 달과") ? "시장이 오를 때도 내릴 때도 나은가요?"
                : title.startsWith("기간을 반") ? "앞뒤 기간 모두 나은가요?"
                : title.startsWith("거래가 활발한") ? "거래가 많은 종목만 사도 나은가요?"
                : title.startsWith("가장 많이") ? "가장 많이 번 5종목을 빼도 나은가요?"
                : title.startsWith("상장폐지") ? "상장폐지된 종목을 모두 잃었다고 봐도 나은가요?"
                : title.startsWith("10억") ? "10억 원을 운용해도 사고팔 수 있나요?"
                : title.startsWith("신호나 순위") ? "아무 종목이나 골랐을 때보다 나은가요?"
                : title.startsWith("시장을 따라") ? "시장이 오른 몫을 빼도 남나요?" : title;
    }

    private static double after(String text, String name) {
        int at = text.indexOf(name);
        return at < 0 ? Double.NaN : Say.number(text.substring(at + name.length()));
    }

    private static final String DELAY = "사고팔 때의 연 초과 성과", TOP = "5종목을 뺐을 때의 연 초과 성과", ZERO = "전액 손실로 봤을 때의 연 초과 성과",
            LIQUID = "절반의 종목만 썼을 때의 연 초과 성과", UP = "오른 달의 월평균 초과 성과", DOWN = "내린 달의 월평균 초과 성과",
            FIRST = "앞 절반에 비교 기준보다 더 불어난 정도", SECOND = "뒤 절반에 비교 기준보다 더 불어난 정도", BEATS = "이 전략이 이긴 비율",
            DRAWS = "무작위로 돌린 횟수", ALPHA = "오른 몫을 뺀 연 수익", BIG = "1%를 넘게 사는 매매의 비율";

    /** 검사의 숫자를 한 문장으로. 아는 모양이 아니면 비어 있다. */
    private static String answer(String t) {
        double up = after(t, UP), down = after(t, DOWN), first = after(t, FIRST), second = after(t, SECOND), v;
        if (!Double.isNaN(v = after(t, DELAY)) || !Double.isNaN(v = after(t, TOP)) || !Double.isNaN(v = after(t, ZERO)) || !Double.isNaN(v = after(t, LIQUID))) {
            return than(v, "연 ");
        }
        if (!Double.isNaN(up) && !Double.isNaN(down)) {
            return "오른 달은 " + Say.signed(up, "%p") + ", 내린 달은 " + Say.signed(down, "%p") + "예요";
        }
        if (!Double.isNaN(first) && !Double.isNaN(second)) {
            return "앞 절반 " + Say.signed(first, "%") + ", 뒤 절반 " + Say.signed(second, "%") + "예요";
        }
        if (!Double.isNaN(v = after(t, BEATS))) {
            double many = after(t, DRAWS);
            return Double.isNaN(many) ? "아무 종목이나 산 것보다 나은 경우가 " + one(v) + "%였어요" : v >= 99.95 ? Say.whole(many) + "번 비교해서 모두 앞섰어요"
                    : Say.whole(many) + "번 비교해서 " + Say.whole(many * v / 100) + "번 앞섰어요";
        }
        if (!Double.isNaN(v = after(t, ALPHA))) {
            return v > 0 ? "연 " + Say.size(v) + "%p가 남았어요" : "남는 수익이 없었어요 (연 " + Say.signed(v, "%p") + ")";
        }
        return Double.isNaN(v = after(t, BIG)) ? "" : "거래량에 비해 큰 주문이 " + one(v) + "%였어요";
    }

    private static String answer(Seen check) {
        String said = answer(check.text());
        return said.isEmpty() || !check.state().equals("none") ? said : said + ". 처음부터 평균보다 덜 벌어서 이것만으로는 알 수 없어요";
    }

    /* ---- 이유 ---- */

    private List<Reason> reasons() {
        List<Reason> out = new ArrayList<>();
        if (verdict.equals("pass")) {
            gate("시도 횟수 보정").ifPresent(g -> out.add(goal("운이 아닐 가능성이 커요", trials(g.text()), "운이 아닐 확률", value(g.text()), 95)));
            if (!Double.isNaN(doubled)) {
                out.add(two("비용을 두 배로 잡아도 평균보다 나아요", "평균과 비교한 1년 수익률 차이예요.", "지금 비용", base, "비용을 두 배로 잡으면", doubled, "%p"));
            }
            gate("파라미터 이웃").ifPresent(g -> out.add(goal("숫자를 조금 바꿔도 결과가 비슷해요", "규칙의 숫자를 조금씩 바꿔서 다시 계산했어요.", "평균보다 나은 규칙", value(g.text()), 70)));
            return out;
        }
        if (verdict.equals("hold")) {   // 횟수가 모자라면 다른 숫자를 믿기 어려우니 그 까닭을 먼저 보인다
            gate("최소 표본").filter(x -> !x.state().equals("good")).map(this::reason).ifPresent(out::add);
        }
        for (String state : List.of("bad", "warn")) {
            gates.stream().filter(x -> !(verdict.equals("hold") && x.title().equals("최소 표본"))).filter(x -> x.state().equals(state)).map(this::reason).filter(x -> x != null).forEach(out::add);
        }
        if (failed("반박 해소") || verdict.equals("reject")) {
            Stream.of("가장 많이", "기간을 반", "오른 달과", "신호를 하루", "신호나 순위", "시장을 따라", "거래가 활발한", "상장폐지", "10억")
                    .flatMap(k -> checks.stream().filter(x -> x.title().startsWith(k) && "warn bad".contains(x.state()))).map(this::doubt).filter(x -> x != null).forEach(out::add);
        }
        return out.size() > 3 ? out.subList(0, 3) : out;
    }

    private java.util.Optional<Seen> gate(String title) {
        return gates.stream().filter(x -> x.title().equals(title)).findFirst();
    }

    private static String trials(String text) {
        Matcher m = TRIALS.matcher(text);
        return m.find() ? "비슷한 전략을 " + m.group(1) + "번 시험한 것까지 반영해서 계산했어요." : "비슷한 전략을 처음 시험한 것이라 시험 횟수로 낮춘 것은 없어요.";
    }

    private Reason reason(Seen g) {
        double v = value(g.text());
        Matcher m;
        return switch (g.title()) {
            case "최소 표본" -> {
                m = SAMPLE.matcher(g.text());
                if (!m.find()) {
                    yield null;
                }
                double many = Say.number(m.group(1));
                yield many >= 100 ? simple("사고판 해가 " + m.group(2) + "개 연도뿐이에요", "4개 연도에 걸쳐 있어야 여러 시장을 겪었다고 볼 수 있어요.")
                        : new Reason(m.group(2) + "년 동안 " + m.group(1) + "번만 사고팔았어요", "횟수가 적으면 우연인지 아닌지 가리기 어려워요.", List.of(), "사고판 횟수", m.group(1) + "번",
                        Say.width(many / 125 * 100), "left:80%", "통과 기준 100번");
            }
            case "비용을 뺀 성과" -> Double.isNaN(base) ? null : two(base > 0 ? "비용이 늘면 평균보다 못해요" : "평균보다 1년에 " + Say.size(base) + "%p 덜 벌었어요",
                    base > 0 ? "자주 사고팔수록 비용이 많이 들어요. 평균과 비교한 1년 수익률 차이예요." : "세금과 수수료를 뺀 결과예요. 평균과 비교한 1년 수익률 차이예요.", "지금 비용", base, "비용을 두 배로 잡으면", doubled, "%p");
            case "시도 횟수 보정" -> goal("운이 아니라고 말하기에는 부족해요", trials(g.text()), "운이 아닐 확률", v, 95);
            case "파라미터 이웃" -> {
                m = NEIGHBORS.matcher(g.text());
                int all = m.find() ? Integer.parseInt(m.group(1)) : 0, win = (int) Math.round(all * v / 100);
                yield goal(win == 0 ? "숫자를 조금만 바꿔도 모두 평균보다 못해요" : "숫자를 조금 바꾸면 " + all + "개 중 " + (all - win) + "개가 평균보다 못해요", "규칙의 숫자를 조금씩 바꿔서 다시 계산했어요.", "평균보다 나은 규칙", v, 70);
            }
            case "단순 버전 비교" -> Double.isNaN(base) || v == base || Math.abs(v - base) < 0.06 ? null : two("규칙을 단순하게 하면 평균보다 못해요", "추가 조건을 뺐더니 결과가 나빠졌어요. 평균과 비교한 1년 수익률 차이예요.",
                    "지금 규칙", base, "추가 조건을 빼면", v, "%p");
            case "시기 쏠림" -> {
                m = BEST.matcher(g.text());
                String year = m.find() ? m.group(1) + "년" : "가장 좋았던 해";
                yield equity.size() < 2 ? simple(Say.josa(year, "을", "를") + " 빼면 평균보다 못해요", soft(g.text()))
                        : two(Say.josa(year, "을", "를") + " 빼면 평균보다 못해요", "좋은 결과가 한 해에 몰려 있어요. 평균과 비교한 누적 수익 차이예요.",
                        "모두 포함", (end(1) / end(2) - 1) * 100, Say.josa(year, "을", "를") + " 빼면", v, "%");
            }
            case "봉인 구간" -> simple("2026년 기록에서는 평균보다 못했어요", "규칙을 정할 때 한 번도 보지 않은 기간이에요.");
            case "규칙을 정한 때" -> simple("과거 결과를 보고 고친 규칙이에요", "과거에 맞춰 고친 규칙은 좋은 결과가 나와도 우연일 수 있어요. 그래서 결과가 좋아도 보류까지만 받을 수 있어요.");
            default -> null;   // 반박 해소는 아래 추가 검사에서 하나씩 보인다
        };
    }

    private Reason doubt(Seen c) {
        String t = c.text(), gap = "평균과 비교한 1년 수익률 차이예요.";
        double up = after(t, UP), down = after(t, DOWN), first = after(t, FIRST), second = after(t, SECOND), v;
        if (!Double.isNaN(v = after(t, TOP)) && base > 0 && v <= 0) {
            return two("5종목을 빼면 평균보다 못해요", "수익이 몇 종목에 몰려 있어요. " + gap, "모두 포함", base, "가장 많이 번 5종목을 빼면", v, "%p");
        }
        if (!Double.isNaN(first) && !Double.isNaN(second)) {
            List<String> half = halves();
            return two(first <= 0 && second <= 0 ? "앞뒤 기간 모두 평균보다 못했어요" : first <= 0 ? half.get(2) + " 평균보다 못했어요" : half.get(3) + " 평균보다 못했어요",
                    first <= 0 && second <= 0 ? "평균과 비교한 누적 수익 차이예요." : "좋은 결과가 " + (first <= 0 ? "뒤쪽" : "앞쪽") + " 기간에 몰려 있어요. 평균과 비교한 누적 수익 차이예요.",
                    half.get(0), first, half.get(1), second, "%");
        }
        if (!Double.isNaN(up) && !Double.isNaN(down)) {
            return two(up <= 0 && down <= 0 ? "시장이 오를 때도 내릴 때도 평균보다 못했어요" : "시장이 " + (up <= 0 ? "오른" : "내린") + " 달에는 평균보다 못했어요", "평균과 비교한 한 달 수익률 차이예요.",
                    "시장이 오른 달", up, "시장이 내린 달", down, "%p");
        }
        if (!Double.isNaN(v = after(t, DELAY)) && base > 0) {
            return two("하루만 늦게 사도 평균보다 못해요", "실제로는 바로 사지 못할 수 있어요. " + gap, "다음 날 사면", base, "하루 더 늦게 사면", v, "%p");
        }
        if (!Double.isNaN(v = after(t, BEATS))) {
            return goal("아무 종목이나 산 것과 차이가 작아요", "종목을 아무렇게나 골라 " + Say.whole(after(t, DRAWS)) + "번 비교했어요.", "이 전략이 이긴 비율", v, 95);
        }
        if (!Double.isNaN(v = after(t, LIQUID)) && base > 0) {
            return two("거래가 많은 종목만 사면 평균보다 못해요", gap, "모두 포함", base, "거래가 많은 절반만", v, "%p");
        }
        if (!Double.isNaN(v = after(t, ZERO)) && base > 0) {
            return two("상장폐지된 종목을 모두 잃었다고 보면 평균보다 못해요", gap, "지금 계산", base, "모두 잃었다고 보면", v, "%p");
        }
        return null;
    }

    /** 기간을 반으로 나눈 이름. 4년을 꽉 채웠으면 해로 적는다. */
    private List<String> halves() {
        if (equity.size() > 2) {
            LocalDate from = LocalDate.parse(String.valueOf(equity.get(1).getFirst())), to = LocalDate.parse(String.valueOf(equity.getLast().getFirst()));
            int years = to.getYear() - from.getYear() + 1;
            if (years == 4 && from.getMonthValue() == 1 && to.getMonthValue() == 12) {
                return List.of(from.getYear() + "~" + (from.getYear() + 1) + "년", (from.getYear() + 2) + "~" + to.getYear() + "년", "처음 2년은", "나중 2년은");
            }
        }
        return List.of("앞쪽 기간", "뒤쪽 기간", "앞쪽 기간에는", "뒤쪽 기간에는");
    }

    private static Reason goal(String title, String text, String label, double v, int goal) {
        return new Reason(title, text, List.of(), label, one(v) + "%", Say.width(v), "left:" + goal + "%", "통과 기준 " + goal + "%");
    }

    private static Reason simple(String title, String text) {
        return new Reason(title, text, List.of(), null, null, null, null, null);
    }

    private static Reason two(String title, String text, String a, double x, String b, double y, String unit) {
        double low = Math.min(0, Math.min(x, y)), high = Math.max(0, Math.max(x, y)), span = Math.max(high - low, 0.1), zero = low == 0 ? 0 : high == 0 ? 96 : Math.max(8, Math.min(88, 96 * -low / span));
        return new Reason(title, text, List.of(bar(a, x, unit, zero, low, high), bar(b, y, unit, zero, low, high)), null, null, null, null, null);
    }

    /** 0의 자리를 두 막대가 함께 쓴다. 왼쪽이 0보다 작은 쪽이다. */
    private static Bar bar(String name, double v, String unit, double zero, double low, double high) {
        double width = v < 0 ? zero * v / low : v > 0 ? (96 - zero) * v / high : 0;
        String at = v < 0 ? String.format(java.util.Locale.ROOT, "right:%.1f%%;width:%.1f%%", 100 - zero, Math.max(1, width))
                : String.format(java.util.Locale.ROOT, "left:%.1f%%;width:%.1f%%", zero, v > 0 ? Math.max(1, width) : 0);
        return new Bar(name, Say.signed(v, unit), Math.abs(v) < 0.05 ? "" : Say.tone(v), at);
    }

    /* ---- 돈으로 보기 ---- */

    private double end(int column) {
        return Say.number(equity.getLast().get(column));
    }

    private void money(Map<String, Object> out) {
        List<List<Object>> metrics = EasyMarket.rows(page.get("metrics"));
        if (equity.size() > 1) {
            out.put("start", Say.month(equity.get(1).getFirst()));
            out.put("mine", Say.money(end(1)));
            out.put("other", Say.money(end(2)));
        }
        metrics.stream().filter(x -> String.valueOf(x.get(0)).startsWith("최대 낙폭")).findFirst().ifPresent(x -> {
            double a = Math.abs(Say.number(x.get(1))), b = Math.abs(Say.number(x.get(2)));
            out.put("fallTitle", "100만 원이 " + Math.round(100 - a) + "만 원까지 줄어든 적이 있어요");
            out.put("fall", List.of(new Bar("이 전략", String.valueOf(x.get(1)), "", Say.width(100 - a)), new Bar(bench(), String.valueOf(x.get(2)), "", Say.width(100 - b))));
            out.put("fallText", fall());
        });
    }

    /** 가장 많이 줄어든 때 */
    private String fall() {
        double top = 0, worst = 0;
        int peak = 0, from = 0, to = 0;
        for (int i = 0; i < equity.size(); i++) {
            double v = Say.number(equity.get(i).get(1));
            if (v > top) {
                top = v;
                peak = i;
            } else if (v / top - 1 < worst) {
                worst = v / top - 1;
                from = peak;
                to = i;
            }
        }
        if (to == 0) {
            return "";
        }
        LocalDate a = LocalDate.parse(String.valueOf(equity.get(Math.max(1, from)).getFirst())), b = LocalDate.parse(String.valueOf(equity.get(to).getFirst()));
        return Say.month(a) + (a.getYear() == b.getYear() && a.getMonth() == b.getMonth() ? "에 가장 많이 줄었어요."
                : "부터 " + (a.getYear() == b.getYear() ? b.getMonthValue() + "월" : Say.month(b)) + " 사이에 가장 많이 줄었어요.");
    }

    private void years(Map<String, Object> out) {
        List<List<Object>> rows = EasyMarket.rows(page.get("years"));
        List<Double> gaps = rows.stream().map(x -> Say.number(x.get(3))).toList();
        long won = gaps.stream().filter(x -> x > 0).count();
        int all = gaps.size();
        out.put("yearTitle", all == 0 ? "" : won == all ? all + "년 모두 평균보다 나았어요" : won == 0 ? all + "년 내내 평균보다 못했어요" : all + "년 중 " + won + "년은 평균보다 나았어요");
        double high = Math.max(0, gaps.stream().mapToDouble(x -> x).max().orElse(0)), low = Math.max(0, -gaps.stream().mapToDouble(x -> x).min().orElse(0));
        double unit = 70 / Math.max(high + low, 1), zero = 15 + high * unit;
        out.put("yearZero", String.format(java.util.Locale.ROOT, "--b:%.1f%%", zero));
        List<Year> years = new ArrayList<>();
        for (int i = 0; i < all; i++) {
            double v = gaps.get(i), h = Math.max(Math.abs(v) * unit, 0.8);
            String side = v < 0 ? "top:%.1f%%;height:%.1f%%" : "bottom:%.1f%%;height:%.1f%%", label = v < 0 ? "top:calc(%.1f%% + 2px)" : "bottom:calc(%.1f%% + 4px)";
            double at = v < 0 ? zero : 100 - zero;
            years.add(new Year(rows.get(i).getFirst() + "년", (Math.round(v) > 0 ? "+" : "") + Math.round(v), Say.tone(Math.round(v)), String.format(java.util.Locale.ROOT, side, at, h),
                    String.format(java.util.Locale.ROOT, label, at + h)));
        }
        out.put("years", years);
    }

    /* ---- AI의 반박 ---- */

    private static final Map<String, String> WEAKNESS = Map.ofEntries(
            Map.entry("그때는 알 수 없던", "그때는 알 수 없던 정보를 쓴 것 아닌가요?"), Map.entry("지금 남아 있는", "지금 남아 있는 종목만 골라서 좋아 보인 것 아닌가요?"),
            Map.entry("여러 번 돌려", "여러 번 시험해서 가장 좋은 것만 고른 것 아닌가요?"), Map.entry("전체 기간의", "나중에야 알 수 있는 값을 미리 쓴 것 아닌가요?"),
            Map.entry("기간이 겹치는", "같은 기간을 여러 번 센 것 아닌가요?"), Map.entry("신호가 나온 가격", "실제로 그 가격에 사고팔 수 있나요?"),
            Map.entry("한 장세", "특정한 시장에서만 통하는 것 아닌가요?"), Map.entry("결과를 본 뒤", "결과를 본 뒤에 규칙을 덧붙인 것 아닌가요?"),
            Map.entry("분할이나 합병", "주식 수가 바뀐 것을 반영하지 않은 것 아닌가요?"), Map.entry("거래정지나", "살 수 없는 종목까지 샀다고 계산한 것 아닌가요?"),
            Map.entry("몇 종목이나", "몇 종목이 크게 오른 덕분 아닌가요?"), Map.entry("거래대금에 비해", "큰돈으로도 사고팔 수 있나요?"),
            Map.entry("왜 통하는지", "왜 통하는지 설명이 약한데, 우연 아닌가요?"));
    private static final Map<String, List<String>> PAIR = Map.of("한 장세", List.of("오른 달과", "기간을 반"), "몇 종목이나", List.of("가장 많이"), "거래대금에 비해", List.of("10억", "거래가 활발한"),
            "왜 통하는지", List.of("시장을 따라", "신호나 순위"), "여러 번 돌려", List.of("신호나 순위"), "지금 남아 있는", List.of("상장폐지"), "신호가 나온 가격", List.of("신호를 하루"));

    private void doubts(Map<String, Object> out) {
        List<Seen> all = seen(page.get("rebuttals"));
        List<Doubt> list = all.stream().map(this::doubted).sorted(Comparator.comparingInt(x -> List.of("bad", "warn", "good").indexOf(x.state()))).toList();
        long right = list.stream().filter(x -> x.state().equals("bad")).count(), open = list.stream().filter(x -> x.state().equals("warn")).count();
        int n = list.size();
        out.put("doubts", list);
        out.put("doubtTitle", n == 0 ? "AI가 찾은 약점이 없어요" : right == n ? "AI가 반박한 " + n + "가지가 모두 맞았어요" : right > 0 ? "AI가 반박한 " + n + "가지 중 " + right + "가지가 맞았어요"
                : open > 0 ? "AI가 반박한 " + n + "가지 중 " + open + "가지는 아직 몰라요" : "AI가 반박한 " + n + "가지는 모두 문제없었어요");
    }

    private Doubt doubted(Seen r) {
        Matcher m = WEAK.matcher(r.note());
        String weakness = m.find() ? m.group(1) : r.note();
        String key = WEAKNESS.keySet().stream().filter(weakness::startsWith).findFirst().orElse("");
        String said = told(r);
        if (said.isEmpty() && !r.state().equals("warn")) {   // 반박과 같은 쪽을 가리키는 검사의 숫자를 쓴다
            String want = r.state().equals("bad") ? "warn" : "good";
            said = PAIR.getOrDefault(key, List.of()).stream().flatMap(k -> checks.stream().filter(x -> x.title().startsWith(k) && x.state().equals(want)))
                    .sorted(Comparator.comparing(x -> !mentions(r.text(), x.text()))).map(EasyReport::told).filter(x -> !x.isEmpty()).findFirst().orElse("");
        }
        String asked = key.startsWith("왜 통하는지") && said.contains("오른 몫") ? "시장이 오른 덕분 아닌가요?"
                : key.startsWith("왜 통하는지") && said.contains("아무 종목") ? "아무 종목이나 사도 비슷하지 않나요?" : WEAKNESS.getOrDefault(key, r.title());
        return new Doubt(asked, !said.isEmpty() ? said + (said.endsWith(".") ? "" : ".") : r.state().equals("warn") ? "지금 있는 기록으로는 확인하지 못했어요."
                : r.state().equals("bad") ? "확인해 보니 맞는 지적이었어요." : "확인해 보니 문제가 없었어요.", r.state(), r.title(), r.text(), r.note());
    }

    /** AI가 적은 글에 그 검사의 숫자가 나오는가 */
    private static boolean mentions(String finding, String check) {
        Matcher m = Pattern.compile("[-+][\\d.]+%p?|[\\d.]+%").matcher(check);
        while (m.find()) {
            if (finding.contains(m.group())) {
                return true;
            }
        }
        return false;
    }

    /** 반박에 답하는 문장. 무엇을 쟀는지까지 적는다. */
    private static String told(Seen c) {
        String t = c.text();
        double up = after(t, UP), down = after(t, DOWN), v;
        if (!Double.isNaN(up) && !Double.isNaN(down)) {
            return up > -0.05 && down > -0.05 ? "시장이 오른 달에도 내린 달에도 평균에 뒤지지 않았어요" : up <= 0 && down <= 0 ? "시장이 오른 달에도 내린 달에도 평균보다 못했어요"
                    : "시장이 " + (up <= 0 ? "오른" : "내린") + " 달에는 평균보다 월 " + Say.size(Math.min(up, down)) + "%p 낮았어요";
        }
        String said = answer(t);
        return said.isEmpty() ? "" : !Double.isNaN(after(t, FIRST)) ? "기간을 반으로 나누면 " + said : !Double.isNaN(v = after(t, TOP)) ? "가장 많이 번 5종목을 " + (v > 0 ? "빼도 " : "빼니 ") + said
                : !Double.isNaN(v = after(t, DELAY)) ? "하루 더 늦게 " + (v > 0 ? "사도 " : "사니 ") + said
                : !Double.isNaN(v = after(t, ZERO)) ? "상장폐지된 종목을 모두 잃었다고 " + (v > 0 ? "봐도 " : "보니 ") + said
                : !Double.isNaN(v = after(t, LIQUID)) ? "거래가 많은 종목만 " + (v > 0 ? "사도 " : "사니 ") + said
                : !Double.isNaN(v = after(t, ALPHA)) ? "시장이 오른 몫을 " + (v > 0 ? "빼도 " : "빼니 ") + said : !Double.isNaN(after(t, BEATS)) ? "아무 종목이나 고른 것과 " + said
                : !Double.isNaN(after(t, BIG)) ? "10억 원을 운용한다고 보면 " + said : said;
    }

    /* ---- 어떻게 되면 통과인가 ---- */

    private static final Pattern NOW = Pattern.compile("지금은 (?:그 기간에 )?(?:비교 기준보다 )?(.*?)(?:이)?다\\.$");

    private List<Flip> flips(Map<String, Object> out) {
        List<Flip> list = new ArrayList<>();
        for (Object line : EasyMarket.list(page.get("flip_conditions"))) {
            String x = String.valueOf(line);
            if (x.contains("봉인 구간")) {
                out.put("sealedText", x.startsWith("그 전에") || verdict.equals("hold") ? "그 전에 2026년 기록으로 확인했을 때 평균보다 낮으면 기각으로 바뀌어요." : "2026년 기록으로 확인했을 때 평균보다 낮으면 기각으로 바뀌어요.");
                continue;
            }
            list.add(flip(x));
        }
        return list;
    }

    private Flip flip(String x) {
        double v = Say.number(x.substring(Math.max(0, x.indexOf("지금은"))));
        String low = "지금은 평균보다 연 " + Say.size(v) + "%p 낮아요";
        if (x.startsWith("매매가")) {
            Matcher m = SAMPLE.matcher(x);
            return new Flip("100번 이상, 4개 연도 이상 사고팔아야 해요", m.find() ? "지금은 " + m.group(1) + "번, " + m.group(2) + "개 연도예요" : soft(x));
        }
        if (x.startsWith("비용을")) {
            return new Flip("비용을 두 배로 잡아도 평균보다 높아야 해요", Double.isNaN(doubled) ? low : "지금은 평균보다 연 " + Say.size(doubled) + "%p 낮아요");
        }
        if (x.startsWith("시도 횟수")) {
            return new Flip("운이 아닐 확률이 95%를 넘어야 해요", "지금은 " + one(v) + "%예요");
        }
        if (x.startsWith("숫자를")) {
            return new Flip("숫자를 조금 바꿔도 70% 이상이 평균보다 나아야 해요", "지금은 " + one(v) + "%예요");
        }
        if (x.startsWith("추가 조건")) {
            return new Flip("추가 조건을 빼도 평균보다 높아야 해요", low);
        }
        if (x.startsWith("가장 좋았던")) {
            return new Flip("가장 좋았던 해를 빼도 평균보다 나아야 해요", "지금은 그 기간에 " + Say.size(v) + "% 덜 불었어요");
        }
        if (x.startsWith("규칙을 정한 뒤")) {
            return new Flip("규칙을 정한 뒤에 쌓인 기록만으로 모두 넘어야 해요", "지금은 과거를 보고 고친 규칙이에요");
        }
        if (x.startsWith("아직 확인하지")) {
            return new Flip("아직 모르는 반박을 확인해서 문제가 없어야 해요", "확인할 기록이 더 쌓여야 해요");
        }
        String[][] known = {{"신호를 하루", "하루 늦게 사도 평균보다 높아야 해요"}, {"시장이 오른 달", "시장이 오를 때도 내릴 때도 평균보다 높아야 해요"}, {"기간을 반", "앞뒤 기간 모두 평균보다 나아야 해요"},
                {"거래가 활발한", "거래가 많은 종목만 사도 평균보다 높아야 해요"}, {"가장 많이", "5종목을 빼도 평균보다 높아야 해요"}, {"상장폐지", "상장폐지된 종목을 모두 잃었다고 봐도 나아야 해요"},
                {"10억", "10억 원을 운용해도 큰 주문이 10%보다 적어야 해요"}, {"아무 종목", "아무 종목이나 산 것보다 확실히 나아야 해요"}, {"시장을 따라", "시장이 오른 몫을 빼도 수익이 남아야 해요"}};
        for (String[] k : known) {
            if (x.startsWith(k[0])) {
                String title = switch (k[0]) {
                    case "시장이 오른 달" -> "오른 달과";
                    case "아무 종목" -> "신호나 순위";
                    default -> k[0];
                };
                return new Flip(k[1], checks.stream().filter(c -> c.title().startsWith(title)).map(EasyReport::now).findFirst().orElse(""));
            }
        }
        return new Flip(soft(x), "");
    }

    private static String now(Seen check) {
        String t = check.text();
        if (check.state().equals("good")) {   // 검사는 넘었는데 AI가 문제로 보았거나 확인하지 못한 것이다
            return "숫자로는 넘었지만, AI의 반박이 아직 풀리지 않았어요";
        }
        double up = after(t, UP), down = after(t, DOWN), v;
        if (!Double.isNaN(up) && !Double.isNaN(down)) {
            return up > 0 || down > 0 ? "지금은 " + (up <= 0 ? "오른" : "내린") + " 달에 월 " + Say.size(Math.min(up, down)) + "%p 낮아요" : "지금은 둘 다 평균보다 낮아요";
        }
        if (!Double.isNaN(v = after(t, DELAY)) || !Double.isNaN(v = after(t, TOP)) || !Double.isNaN(v = after(t, ZERO)) || !Double.isNaN(v = after(t, LIQUID))) {
            return "지금은 평균보다 연 " + Say.size(v) + "%p " + (v > 0 ? "높아요" : "낮아요");
        }
        if (!Double.isNaN(v = after(t, BIG))) {
            return "지금은 " + one(v) + "%예요";
        }
        String said = answer(t);
        return said.isEmpty() ? "" : "지금은 " + said;
    }
}
