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
        return text.substring(key(text).isEmpty() ? 0 : key(text).length() + 2);
    }

    /** 오른 값은 up, 내린 값은 down. 0이나 숫자가 아닌 글자는 빈 글자다. */
    public String tone(String value) {
        Matcher m = NUMBER.matcher(value == null ? "" : value);
        if (!m.find() || m.group(2).chars().noneMatch(c -> c >= '1' && c <= '9')) {
            return "";
        }
        return m.group(1).equals("-") ? "down" : "up";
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
