package com.arbiter.web;

import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.io.InputStream;
import java.util.List;
import java.util.Map;

/**
 * 업종, ETF, 전략을 쉬운 말로 적어 둔 easy.json을 읽는다. ETF 설명은 상품 소개 글로 확인한 것만 적는다.
 * 목록에 없는 것은 지어내지 않고 비워 둔다.
 */
@Component("easy")
public class EasyWords {

    private record Lists(Map<String, List<String>> sectors, Map<String, List<String>> etfs, Map<String, String> strategies) {
    }

    private final Lists lists;

    EasyWords(JsonMapper json) throws IOException {
        try (InputStream in = new ClassPathResource("easy.json").getInputStream()) {
            lists = json.readValue(in, new TypeReference<>() {
            });
        }
    }

    /** 업종 이름마다 쉬운 이름과 설명 */
    Map<String, List<String>> sectors() {
        return lists.sectors();
    }

    /** 상품 이름마다 무엇에 투자하는지와 짧게 부르는 말 */
    Map<String, List<String>> etfs() {
        return lists.etfs();
    }

    /** 전략을 쉽게 한 줄로. 적어 둔 것이 없으면 제출한 글을 그대로 쓴다. */
    public String strategy(String name, String text) {
        return lists.strategies().getOrDefault(name, text);
    }
}
