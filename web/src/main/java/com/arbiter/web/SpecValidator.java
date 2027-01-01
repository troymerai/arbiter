package com.arbiter.web;

import com.networknt.schema.InputFormat;
import com.networknt.schema.Schema;
import com.networknt.schema.SchemaRegistry;
import com.networknt.schema.SpecificationVersion;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.io.InputStream;
import java.util.List;
import java.util.Set;

/** 저장소의 contracts/schemas 파일로 전략 명세를 검사한다. 작업 서버(Python)가 같은 파일을 쓴다. */
@Component
class SpecValidator {

    private final Schema schema;
    private final JsonMapper json;

    SpecValidator(JsonMapper json) throws IOException {
        this.json = json;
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
            return List.of("JSON 형식이 맞지 않아요.");
        }
    }

    /** 종목에만 있는 값. ETF에는 재무제표와 수급, 업종이 없어서 이 값으로 고르면 아무것도 사지 못한다. */
    private static final Set<String> STOCK_ONLY = Set.of("book_to_price", "earnings_yield", "roe", "profitability", "earnings_growth",
            "foreign_buying", "institution_buying", "both_buying", "foreign_days", "institution_days", "supply_osc", "supply_level",
            "sector_strength");

    /** 형식은 맞지만 계산할 수 없는 명세면 그 까닭, 아니면 null. 이름의 길이도 여기에서 본다. */
    String unfit(String text) {
        JsonNode spec = json.readTree(text);
        int length = spec.path("name").asString("").strip().length();
        if (length < 1 || length > 60) {
            return "전략 이름은 1자에서 60자 사이로 적어 주세요.";
        }
        boolean etf = !spec.path("universe").path("kind").asString("kr_stock_top_cap").equals("kr_stock_top_cap");
        return etf && spec.path("rule").findValuesAsString("kind").stream().anyMatch(STOCK_ONLY::contains)
                ? "ETF에는 회사의 이익이나 외국인·기관이 산 금액 같은 값이 없어요. 가격을 보는 기준으로 바꿔 주세요." : null;
    }
}
