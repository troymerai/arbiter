package com.arbiter.web;

import org.springframework.stereotype.Component;
import org.springframework.ui.Model;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;
import java.util.Map;

/** 작업 서버가 만든 화면 글자(JSON)를 화면에 넘긴다. 그래프에 쓸 줄은 글자로 한 번 더 넣는다. */
@Component
class Pages {

    private final JsonMapper json;
    private final Wording wording;

    Pages(JsonMapper json, Wording wording) {
        this.json = json;
        this.wording = wording;
    }

    Map<String, Object> read(String text) {
        return json.readValue(text, new TypeReference<>() {
        });
    }

    String write(Object part) {
        return json.writeValueAsString(part);
    }

    /** 기록장처럼 고칠 수 없는 곳에 저장된 글은 화면에 보일 말로 바꿔 읽는다. */
    @SuppressWarnings("unchecked")
    Map<String, Object> said(String text) {
        return (Map<String, Object>) wording.sayAll(read(text));
    }

    List<String> said(List<String> lines) {
        return lines.stream().map(wording::say).toList();
    }

    /** name은 화면에서 부를 이름, lines는 두 선의 이름이다. lines가 없으면 자료의 첫 두 칸 이름을 쓴다. */
    void put(Model model, String name, Map<String, Object> page, List<String> lines) {
        model.addAttribute(name, page);
        model.addAttribute(name + "Equity", json.writeValueAsString(page.get("equity")));
        if (page.get("drawdown") != null) {   // 가장 높았던 날을 1로 본 값이라, 그보다 얼마나 떨어졌는지로 바꾼다
            model.addAttribute(name + "Fall", json.writeValueAsString(EasyMarket.rows(page.get("drawdown")).stream()
                    .map(x -> List.of(x.get(0), Say.number(x.get(1)) - 1, Say.number(x.get(2)) - 1)).toList()));
        }
        List<?> names = lines != null ? lines : page.get("columns") instanceof List<?> all ? all.subList(0, 2) : List.of();
        model.addAttribute(name + "Names", json.writeValueAsString(names));
    }
}
