package com.arbiter.web;

import java.time.LocalDate;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

/** 쉬운 문장을 만들 때 쓰는 것들. 숫자는 작업 서버가 만든 글자에서 읽는다. */
final class Say {

    private static final Pattern NUMBER = Pattern.compile("[-+]?\\d[\\d,]*(?:\\.\\d+)?");
    private static final Pattern POLITE = Pattern.compile("(.)([가-힣])니다");
    private static final List<String> VERBS = List.of("움직", "보", "쓰", "높", "줄", "쌓", "모", "섞", "붙", "먹");   // "움직입니다"는 "움직여요"다

    private Say() {
    }

    /** "+7.3%p"에서 7.3, "1,058.76조"에서 1058.76. 숫자가 없으면 NaN이다. */
    static double number(Object text) {
        Matcher m = NUMBER.matcher(String.valueOf(text));
        return m.find() ? Double.parseDouble(m.group().replace(",", "").replace("+", "")) : Double.NaN;
    }

    /** 억 원 단위. "+1.35조"는 13500이다. */
    static double eok(Object text) {
        return number(text) * (String.valueOf(text).contains("조") ? 10_000 : 1);
    }

    /** 받침을 보고 고른다. 괄호 안은 읽지 않는다. */
    static String josa(String word, String closed, String open) {
        String bare = word.replaceAll("\\([^)]*\\)$", "");
        char last = bare.isEmpty() ? ' ' : bare.charAt(bare.length() - 1);
        boolean ends = last >= '가' && last <= '힣' ? (last - '가') % 28 > 0 : "013678LMNRlmnr".indexOf(last) >= 0;
        return word + (ends ? closed : open);
    }

    /** "외국인과 기관" */
    static String and(List<String> words) {
        return words.size() < 2 ? String.join("", words)
                : josa(String.join(", ", words.subList(0, words.size() - 1)), "과 ", "와 ") + words.getLast();
    }

    static String day(Object iso) {
        LocalDate d = LocalDate.parse(String.valueOf(iso));
        return d.getMonthValue() + "월 " + d.getDayOfMonth() + "일";
    }

    /** 해가 다르면 해까지 적는다. */
    static String day(Object iso, Object today) {
        int year = LocalDate.parse(String.valueOf(iso)).getYear();
        return (year == LocalDate.parse(String.valueOf(today)).getYear() ? "" : year + "년 ") + day(iso);
    }

    static String month(Object iso) {
        LocalDate d = LocalDate.parse(String.valueOf(iso));
        return d.getYear() + "년 " + d.getMonthValue() + "월";
    }

    static String whole(double x) {
        return String.format(Locale.ROOT, "%,d", Math.round(x));
    }

    /** 부호를 뺀 크기. 5.93은 "5.9" */
    static String size(double x) {
        return String.format(Locale.ROOT, "%.1f", Math.abs(x));
    }

    static String signed(double x, String unit) {
        return Math.abs(x) < 0.05 ? "0.0" + unit : String.format(Locale.ROOT, "%+.1f", x) + unit;
    }

    /** 100만 원으로 시작했다면 얼마가 됐나. 1.609는 "161만 원" */
    static String money(double times) {
        return whole(times * 100) + "만 원";
    }

    static String tone(double x) {
        return x > 0 ? "up" : x < 0 ? "down" : "";
    }

    /** 가운데에서 왼쪽이나 오른쪽으로 뻗는 막대의 자리. 화면의 data-s에 넣는다. */
    static String axis(double value, double most) {
        return String.format(Locale.ROOT, "%s:50%%;width:%.1f%%", value < 0 ? "right" : "left", most > 0 ? Math.abs(value) / most * 50 : 0);
    }

    static String width(double percent) {
        return String.format(Locale.ROOT, "width:%.1f%%", Math.max(0, Math.min(100, percent)));
    }

    static String join(List<String> lines) {
        return lines.stream().filter(x -> !x.isBlank()).collect(Collectors.joining(" "));
    }

    /** 화면에 건넬 문장을 담는 상자. 자료에 없어서 만들지 못한 문장은 null로 읽혀서 화면이 그 칸만 뺀다. */
    static final class Box extends LinkedHashMap<String, Object> {

        @Override
        public boolean containsKey(Object key) {
            return true;
        }
    }

    /** 저장된 글의 "-습니다"를 "-해요"로 바꾼다. 숫자와 나머지는 그대로다. */
    static String soft(String text) {
        Matcher m = POLITE.matcher(text);
        StringBuilder out = new StringBuilder();
        while (m.find()) {
            m.appendReplacement(out, Matcher.quoteReplacement(ending(m.group(1), m.group(2).charAt(0), text.substring(0, m.start(1) + 1))));
        }
        return m.appendTail(out).toString();
    }

    /** AI가 쓴 글의 "-한다"를 "-해요"로 바꾼다. 확실한 말끝만 바꾸고, 모르는 말끝은 그대로 둔다. */
    static String plain(String text) {
        Matcher m = WRITTEN.matcher(soft(text));
        StringBuilder out = new StringBuilder();
        while (m.find()) {
            String last = m.group(1);
            String said = ENDS.entrySet().stream().filter(e -> last.endsWith(e.getKey())).findFirst()
                    .map(e -> last.substring(0, last.length() - e.getKey().length()) + e.getValue()).orElse(null);
            char stem = last.charAt(last.length() - 2);
            if (said == null && stem == '이') {
                char noun = last.length() > 2 ? last.charAt(last.length() - 3) : '%';
                said = last.substring(0, last.length() - 2) + (noun >= '가' && noun <= '힣' && (noun - '가') % 28 > 0 ? "이에요" : "예요");
            } else if (said == null && stem >= '가' && (stem - '가') % 28 == 20) {
                said = last.substring(0, last.length() - 1) + "어요";   // 했다, 정했다, 있다
            }
            m.appendReplacement(out, Matcher.quoteReplacement(said == null ? last : said));
        }
        return m.appendTail(out).toString();
    }

    private static final Pattern WRITTEN = Pattern.compile("([^\\s.]+다)(?=[.]?(\\s|$))");
    private static final Map<String, String> ENDS = ends("한다", "해요", "된다", "돼요", "본다", "봐요", "산다", "사요", "판다", "팔아요", "쓴다", "써요",
            "고른다", "골라요", "담는다", "담아요", "바꾼다", "바꿔요", "잡는다", "잡아요", "둔다", "둬요", "뺀다", "빼요", "매긴다", "매겨요", "센다", "세요",
            "따른다", "따라요", "않는다", "않아요", "넘는다", "넘어요", "없다", "없어요", "않다", "않아요", "높다", "높아요", "낮다", "낮아요", "크다", "커요",
            "작다", "작아요", "같다", "같아요", "아니다", "아니에요", "나눈다", "나눠요", "정한다", "정해요", "보인다", "보여요", "오른다", "올라요", "내린다", "내려요",
            "떨어진다", "떨어져요", "지난다", "지나요", "맞춘다", "맞춰요");

    private static Map<String, String> ends(String... pairs) {
        Map<String, String> map = new LinkedHashMap<>();
        for (int i = 0; i < pairs.length; i += 2) {
            map.put(pairs[i], pairs[i + 1]);
        }
        return map;
    }

    private static String ending(String before, char last, String head) {
        char stem = before.charAt(0);
        if (last == '습') {  // 있습니다, 좋습니다
            int vowel = vowel(stem);
            boolean bright = (vowel == 0 || vowel == 8) && (stem - '가') % 28 != 20;   // 지난 일의 "았"은 언제나 "았어요"다
            return before + (bright ? "아요" : "어요");
        }
        if ((last - '가') % 28 != 17) {
            return before + last + "니다";
        }
        if (last == '입') {
            if (VERBS.stream().anyMatch(head::endsWith)) {
                return before + "여요";
            }
            return josa(before, "이에요", "예요");
        }
        if (last == '닙') {
            return before + "니에요";
        }
        char open = (char) (last - 17);
        int first = (open - '가') / 588;
        return before + switch (vowel(open)) {
            case 0 -> open == '하' ? "해요" : open + "요";
            case 8 -> join(first, 9) + "요";     // 봅니다 봐요
            case 11 -> join(first, 10) + "요";   // 됩니다 돼요
            case 13 -> join(first, 14) + "요";   // 줍니다 줘요
            case 18 -> join(first, 4) + "요";    // 큽니다 커요
            case 20 -> join(first, 6) + "요";    // 집니다 져요
            default -> open + "요";
        };
    }

    private static int vowel(char c) {
        return (c - '가') % 588 / 28;
    }

    private static char join(int first, int vowel) {
        return (char) ('가' + first * 588 + vowel * 28);
    }
}
