package com.arbiter.web;

import org.springframework.stereotype.Component;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 작업 서버가 만든 글자를 화면의 칸에 나눠 놓는다. 숫자를 바꾸거나 반올림하지 않는다. */
@Component("words")
public class Words {

    private static final Pattern NUMBER = Pattern.compile("^([+-]?)([0-9.]+)");

    /** "샤프 비율 (1년이 안 돼 이르다)"에서 괄호 앞. */
    public String head(String text) {
        int at = text.indexOf(" (");
        return at < 0 ? text : text.substring(0, at);
    }

    /** 괄호 안의 글자. 없으면 빈 글자다. */
    public String tail(String text) {
        int at = text.indexOf(" (");
        return at < 0 || !text.endsWith(")") ? "" : text.substring(at + 2, text.length() - 1);
    }

    /** "대상: 코스피와 …"에서 쌍점 앞. 쌍점이 없으면 빈 글자다. */
    public String key(String text) {
        int at = text.indexOf(": ");
        return at < 0 || at > 12 ? "" : text.substring(0, at);
    }

    public String body(String text) {
        String body = text.substring(key(text).isEmpty() ? 0 : key(text).length() + 2);
        for (String[] x : WHEN) {
            body = body.replaceAll(x[0] + "(?= 그리고 |\\. |$)", x[1]);
        }
        return body;
    }

    /** 사고파는 조건의 끝. "~보다 크다"를 "~보다 클 때"로 적는다. */
    private static final String[][] WHEN = {{"같다", "같을 때"}, {"보다 크다", "보다 클 때"}, {"보다 작다", "보다 작을 때"},
            {"넘어선다", "넘어설 때"}, {"내려간다", "내려갈 때"}};

    /** AI가 풀어 쓴 해석의 말끝을 화면의 말투로 바꾼다. */
    public String plain(String text) {
        return text == null ? "" : Say.plain(text);
    }

    /** 오른 값은 up, 내린 값은 down. 0이나 숫자가 아닌 글자는 빈 글자다. */
    public String tone(String value) {
        Matcher m = NUMBER.matcher(value == null ? "" : value);
        if (!m.find() || m.group(2).chars().noneMatch(c -> c >= '1' && c <= '9')) {
            return "";
        }
        return m.group(1).equals("-") ? "down" : "up";
    }

    /** 연 초과 성과 "+7.32%"를 "+7.3%p"로 짧게 적는다. 자세한 값은 보고서의 지표 창에 있다. */
    public String points(String value) {
        double v = Say.number(value);
        return Double.isNaN(v) ? "" : Say.signed(v, "%p");
    }

    /** 규칙 한 줄의 제목을 묻는 말로. "고르기: …"는 "어떤 기준으로 고르나요"다. */
    public String ask(String line) {
        return switch (key(line)) {
            case "대상" -> "어떤 상품 중에서";
            case "고르기", "종목 선정" -> "어떤 기준으로 고르나요";
            case "거르기", "필터" -> "먼저 거르는 조건";
            case "갈아타기", "교체", "교체 주기" -> "언제 바꾸나요";
            case "사는 조건", "매수 조건" -> "언제 사나요";
            case "파는 조건", "매도 조건" -> "언제 파나요";
            case "보유" -> "얼마나 담나요";
            case "체결" -> "어떤 가격에 사고파나요";
            default -> key(line);
        };
    }

    /** 지표의 뜻. 모르는 지표는 null이다. */
    public String meaning(String metric) {
        return switch (head(metric)) {
            case "연수익률", "연 수익률" -> "1년에 평균 얼마나 벌었는지예요.";
            case "누적 수익률", "수익률" -> "처음부터 지금까지 모두 얼마나 벌었는지예요.";
            case "연 초과수익" -> "비용을 빼고 평균보다 1년에 얼마나 더 벌었는지예요.";
            case "변동성" -> "가격이 얼마나 크게 오르내리는지예요. 클수록 하루하루 차이가 커요.";
            case "최대 낙폭" -> "가장 높았던 때부터 가장 많이 떨어진 폭이에요.";
            case "샤프 비율" -> "가격 변동에 비해 얼마나 벌었는지예요. 높을수록 좋아요.";
            case "소르티노 비율" -> "샤프 비율과 비슷하지만, 떨어질 때의 변동만 따져요.";
            default -> null;
        };
    }

    /** 표시에 쓰는 짧은 말. 보고서의 "판단 보류"와 같은 뜻이다. */
    public String verdict(String verdict) {
        return switch (verdict == null ? "" : verdict) {
            case "pass" -> "통과";
            case "hold" -> "보류";
            case "reject" -> "기각";
            default -> "";
        };
    }
}
