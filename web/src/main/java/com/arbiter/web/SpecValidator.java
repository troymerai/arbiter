package com.arbiter.web;

import com.networknt.schema.InputFormat;
import com.networknt.schema.Schema;
import com.networknt.schema.SchemaRegistry;
import com.networknt.schema.SpecificationVersion;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.io.InputStream;
import java.util.List;

/** 저장소의 contracts/schemas 파일로 전략 명세를 검사한다. 작업 서버(Python)가 같은 파일을 쓴다. */
@Component
class SpecValidator {

    private final Schema schema;

    SpecValidator() throws IOException {
        try (InputStream in = new ClassPathResource("schemas/strategy-spec.v1.json").getInputStream()) {
            schema = SchemaRegistry.withDefaultDialect(SpecificationVersion.DRAFT_2020_12).getSchema(in, InputFormat.JSON);
        }
    }

    /** 틀린 곳의 목록. 비어 있으면 형식에 맞다. */
    List<String> problems(String json) {
        try {
            return schema.validate(json, InputFormat.JSON).stream()
                    .map(e -> e.getInstanceLocation().getNameCount() == 0 ? e.getMessage()
                            : e.getInstanceLocation() + ": " + e.getMessage()).distinct().limit(10).toList();
        } catch (RuntimeException e) {
            return List.of("JSON 형식이 올바르지 않습니다.");
        }
    }
}
