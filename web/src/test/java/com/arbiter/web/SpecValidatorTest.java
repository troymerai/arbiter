package com.arbiter.web;

import org.junit.jupiter.api.Test;
import org.springframework.core.io.Resource;
import org.springframework.core.io.support.PathMatchingResourcePatternResolver;

import tools.jackson.databind.json.JsonMapper;

import java.nio.charset.StandardCharsets;

import static org.assertj.core.api.Assertions.assertThat;

class SpecValidatorTest {

    private final SpecValidator validator = new SpecValidator(JsonMapper.shared());

    SpecValidatorTest() throws Exception {
    }

    @Test
    void 저장소의_예시_명세를_모두_읽는다() throws Exception {
        Resource[] found = new PathMatchingResourcePatternResolver().getResources("classpath:examples/strategy-spec.*.json");
        assertThat(found).hasSizeGreaterThanOrEqualTo(5);
        for (Resource r : found) {
            assertThat(validator.problems(r.getContentAsString(StandardCharsets.UTF_8))).as(r.getFilename()).isEmpty();
        }
    }

    @Test
    void 틀린_명세는_어디가_틀렸는지_알려_준다() {
        assertThat(validator.problems("{\"spec_version\": \"1\"}")).isNotEmpty().noneMatch(p -> p.startsWith(":"));
        assertThat(validator.problems("JSON이 아님")).containsExactly("JSON 형식이 맞지 않아요.");
    }
}
