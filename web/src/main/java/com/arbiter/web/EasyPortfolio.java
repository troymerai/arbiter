package com.arbiter.web;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 모의 포트폴리오와 성과 화면의 쉬운 문장. 숫자는 작업 서버가 저장한 글자에서 읽는다. */
final class EasyPortfolio {

    private static final Pattern RETURN = Pattern.compile("수익률 ([-+]?[\\d,.]+)%, 같은 종목군 평균 ([-+]?[\\d,.]+)%");

    public record Step(String title, String text) {
    }

    /** 담은 것 하나: 이름, 비중, 수익 기여, 위험 기여 */
    public record Part(String name, String weight, String gain, String risk, String width) {
    }

    public record Tracked(Object id, String name, String verdict, String text, String bar, String axis) {
    }

    private EasyPortfolio() {
    }

    private static boolean index(String name) {
        return name.startsWith("코스피");
    }

    static Map<String, Object> of(Map<String, Object> page) {
        Map<String, Object> out = new Say.Box();
        List<Part> parts = EasyMarket.rows(page.get("parts")).stream().map(x -> new Part(String.valueOf(x.get(0)), String.valueOf(x.get(1)), String.valueOf(x.get(2)),
                String.valueOf(x.get(3)), Say.width(Say.number(x.get(1))))).toList();
        long many = parts.stream().filter(x -> !index(x.name())).count();
        String rest = parts.stream().filter(x -> index(x.name())).map(Part::weight).findFirst().orElse("0%").replace(".0%", "%");
        out.put("parts", many == 0 ? List.of() : parts);
        out.put("title", many == 0 ? "통과한 전략이 없어서, 코스피 지수만 담고 있어요" : "통과한 전략 " + many + "개를 담고 있어요");
        money(out, page);
        out.put("alone", many == 0);   // 지수만 담았으면 견줄 선이 똑같아서 하나만 그린다
        out.put("note", live(page) ? "오늘까지의 시세로 계산한 결과예요. 실제 돈으로 사고팔지는 않아요." : year(page) + "년 시세로 계산한 연습 결과예요. 실제로 운용한 성과가 아니에요.");
        String rules = String.valueOf(page.get("rules"));
        out.put("steps", List.of(new Step("검사를 모두 넘어야 담아요", "보류나 기각이면 담지 않아요."),
                new Step("전략마다 같은 비중으로 담아요", "한 전략은 최대 " + find(rules, "한도는 ([\\d.]+%)", "25%") + "까지예요."),
                new Step("남은 돈은 코스피 지수에 넣어요", "지금은 " + Say.josa(rest, "이", "가") + " 지수예요."),
                new Step("예상보다 많이 떨어지면 빼요", "과거 최대 낙폭의 " + find(rules, "낙폭의 ([\\d.]+배)", "1.5배") + "가 기준이에요."),
                new Step("분기마다 다시 검사해요", "통과하지 못하면 포트폴리오에서 빠져요.")));
        out.put("rules", EasyMarket.list(page.get("rules")).stream().map(x -> Say.soft(String.valueOf(x))).toList());
        tracked(out, page);
        out.put("asOf", asOf(page));
        return out;
    }

    private static boolean live(Map<String, Object> page) {
        return "live".equals(page.get("kind"));
    }

    private static String year(Map<String, Object> page) {
        return String.valueOf(page.get("as_of")).substring(0, 4);
    }

    private static String asOf(Map<String, Object> page) {
        return live(page) ? Say.day(page.get("as_of")) + " 장 마감 기준" : year(page) + "년 시뮬레이션";
    }

    private static String find(String text, String pattern, String usual) {
        Matcher m = Pattern.compile(pattern).matcher(text);
        return m.find() ? m.group(1) : usual;
    }

    private static void money(Map<String, Object> out, Map<String, Object> page) {
        List<List<Object>> equity = EasyMarket.rows(page.get("equity"));
        out.put("start", Say.month(page.get("started")));
        if (equity.size() > 1) {
            double first = Say.number(equity.getFirst().get(1)), other = Say.number(equity.getFirst().get(2));
            out.put("mine", Say.money(Say.number(equity.getLast().get(1)) / first));
            out.put("other", Say.money(Say.number(equity.getLast().get(2)) / other));
        }
    }

    private static void tracked(Map<String, Object> out, Map<String, Object> page) {
        record One(Map<String, Object> row, double mine, double usual) {
        }
        List<One> all = new ArrayList<>();
        for (Object x : EasyMarket.list(page.get("tracked"))) {
            Map<String, Object> row = EasyMarket.map(x);
            Matcher m = RETURN.matcher(String.valueOf(row.get("text")));
            if (m.find()) {
                all.add(new One(row, Say.number(m.group(1)), Say.number(m.group(2))));
            }
        }
        if (all.isEmpty()) {
            out.put("tracked", List.of());
            return;
        }
        all.sort(Comparator.comparingDouble(x -> -x.mine()));
        double low = Math.min(0, all.stream().mapToDouble(One::mine).min().orElse(0)), high = all.stream().mapToDouble(x -> Math.max(x.mine(), x.usual())).max().orElse(1) * 1.02;
        double span = Math.max(high - low, 1), zero = -low / span * 100;
        out.put("tracked", all.stream().map(x -> {
            double end = (x.mine() - low) / span * 100, left = Math.min(zero, end);
            return new Tracked(x.row().get("strategy_id"), String.valueOf(x.row().get("name")), String.valueOf(x.row().get("verdict")), String.format(Locale.ROOT, "%.1f%%", x.mine()),
                    String.format(Locale.ROOT, "left:%.1f%%;width:%.1f%%;background:var(--%s);border-radius:%s", left, Math.max(0.5, Math.abs(end - zero)), x.mine() > x.usual() ? "brand" : "cmp",
                            x.mine() < 0 ? "5px 0 0 5px" : "0 5px 5px 0"),
                    String.format(Locale.ROOT, "--z:%.1f%%", (x.usual() - low) / span * 100));
        }).toList());
        long better = all.stream().filter(x -> x.mine() > x.usual()).count();
        boolean passed = all.stream().anyMatch(x -> "pass".equals(x.row().get("verdict")));
        out.put("trackedTitle", passed ? "전략 " + all.size() + "개를 계속 지켜보고 있어요" : "통과하지 못한 전략도 계속 지켜봐요");
        Map<String, Long> usual = new LinkedHashMap<>();   // 비교하는 평균: 주식과 업종 ETF가 다르다
        all.forEach(x -> usual.merge(String.format(Locale.ROOT, "%.1f%%", x.usual()), 1L, Long::sum));
        List<String> order = usual.entrySet().stream().sorted(Map.Entry.<String, Long>comparingByValue().reversed()).map(Map.Entry::getKey).toList();
        String averages = order.getFirst();
        if (order.size() > 1) {
            List<String> names = all.stream().filter(x -> !String.format(Locale.ROOT, "%.1f%%", x.usual()).equals(order.getFirst())).map(x -> String.valueOf(x.row().get("name"))).toList();
            averages += order.size() == 2 && names.stream().allMatch(x -> x.contains("업종 ETF")) ? ", 업종 ETF는 " + order.get(1) : ", 고르는 후보가 다르면 " + String.join(", ", order.subList(1, order.size()));
        }
        out.put("trackedText", (live(page) ? "판결한 뒤부터 지금까지의 수익률이에요. " : year(page) + "년 한 해 수익률이에요. ") + "세로선은 비교한 평균(" + averages + ")이에요. " + all.size() + "개 중 " + better
                + "개가 평균보다 높았어요.");
    }

    /** 전략 하나를 판결 뒤에 굴려 본 화면 */
    static Map<String, Object> track(Map<String, Object> page) {
        Map<String, Object> out = new Say.Box();
        money(out, page);
        List<List<Object>> metrics = EasyMarket.rows(page.get("metrics"));
        double gap = metrics.isEmpty() ? 0 : Say.number(metrics.getFirst().get(1)) - Say.number(metrics.getFirst().get(2));
        String when = live(page) ? "판결 이후 평균보다 " : year(page) + "년에는 평균보다 ";
        out.put("title", Math.abs(gap) < 0.05 ? when.replace("평균보다", "평균과") + "비슷하게 벌었어요" : when + Say.size(gap) + "%p " + (gap > 0 ? "더 벌었어요" : "덜 벌었어요"));
        out.put("note", live(page) ? "판결한 뒤의 시세로 계산한 결과예요. 실제 돈으로 사고팔지는 않아요." : "이미 심사에 쓴 기간을 다시 계산한 연습 결과예요. 실제로 운용한 성과가 아니에요.");
        int in = EasyMarket.list(page.get("joining")).size(), gone = EasyMarket.list(page.get("leaving")).size(), now = EasyMarket.list(page.get("holdings")).size();
        out.put("signal", in + gone == 0 ? "바꿀 종목이 없어요" : in == 0 ? gone + "종목을 뺄 차례예요" : gone == 0 ? in + "종목을 새로 담을 차례예요" : in + "종목을 새로 담고, " + gone + "종목을 뺄 차례예요");
        out.put("held", now == 0 ? "지금은 모두 현금이에요" : "지금 " + now + "종목을 담고 있어요");
        out.put("fall", fall(metrics));
        out.put("asOf", asOf(page));
        return out;
    }

    static String fall(List<List<Object>> metrics) {
        return metrics.stream().filter(x -> String.valueOf(x.getFirst()).startsWith("최대 낙폭")).findFirst()
                .map(x -> "가장 많이 떨어졌을 때는 " + x.get(1) + "였어요").orElse("가장 높았던 때보다 얼마나 떨어졌나요?");
    }
}
