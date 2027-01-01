package com.arbiter.web;

import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 작업 서버가 저장해 둔 글을 화면에 보일 말로 바꾼다. 고칠 말의 목록은 contracts/words.json 하나이고 작업 서버도 같은 것을 읽는다.
 * 기록장은 고칠 수 없으므로 보여 줄 때만 바꾼다. 숫자는 건드리지 않는다.
 */
@Component("wording")
public class Wording {

    private static final List<String> OPEN = List.of("는", "가", "를", "와", "로");    // 받침이 없을 때
    private static final List<String> CLOSED = List.of("은", "이", "을", "과", "으로");  // 받침이 있을 때
    private static final Set<String> AS_IS = Set.of("name", "original_text", "spec", "rule_hash");

    private record Swap(Pattern from, String to) {
    }

    private final List<Swap> swaps = new ArrayList<>();

    Wording(JsonMapper json) throws IOException {
        try (InputStream in = new ClassPathResource("words.json").getInputStream()) {
            for (List<String> pair : json.readValue(in, new TypeReference<List<List<String>>>() {
            })) {
                swaps.add(new Swap(Pattern.compile(Pattern.quote(pair.get(0)) + "(?:(은|는|이|가|을|를|과|와|으로|로)(?![가-힣]))?"), pair.get(1)));
            }
        }
    }

    public String say(String text) {
        for (Swap s : swaps) {
            Matcher m = s.from.matcher(text);
            if (m.find()) {
                text = m.replaceAll(x -> Matcher.quoteReplacement(s.to + particle(s.to, x.group(1))));
            }
        }
        return text;
    }

    /** 이름과 적은 글, 규칙 명세는 쓴 그대로 둔다. */
    Object sayAll(Object value) {
        return switch (value) {
            case String text -> say(text);
            case List<?> list -> list.stream().map(this::sayAll).toList();
            case Map<?, ?> map -> {
                Map<Object, Object> out = new LinkedHashMap<>();
                map.forEach((k, v) -> out.put(k, v == null || AS_IS.contains(k) ? v : sayAll(v)));
                yield out;
            }
            case null, default -> value;
        };
    }

    private static String particle(String word, String old) {
        if (old == null || word.isEmpty()) {
            return old == null ? "" : old;
        }
        int at = Math.max(OPEN.indexOf(old), CLOSED.indexOf(old));
        char last = word.charAt(word.length() - 1);
        int ending = last >= '가' && last <= '힣' ? (last - '가') % 28 : 0;
        return ending == 0 || (at == 4 && ending == 8) ? OPEN.get(at) : CLOSED.get(at);
    }
}
