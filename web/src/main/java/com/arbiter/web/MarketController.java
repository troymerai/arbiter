package com.arbiter.web;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;

import java.util.Map;

/** 로그인하면 가장 먼저 보는 시장 상태. 숫자는 작업 서버가 만든 글자를 그대로 보여 준다. */
@Controller
class MarketController {

    private final JdbcClient db;
    private final Pages pages;
    private final boolean showFlows;

    /** 수급은 한국투자증권 약관 때문에 이 컴퓨터에서만 보인다. 밖에 공개하는 서버에서는 arbiter.market-flows를 끈다. */
    MarketController(JdbcClient db, Pages pages, @Value("${arbiter.market-flows}") boolean showFlows) {
        this.db = db;
        this.pages = pages;
        this.showFlows = showFlows;
    }

    @GetMapping("/market")
    String market(Model model) {
        db.sql("SELECT page::text, CASE WHEN ? THEN flows::text END AS flows FROM market_pages ORDER BY as_of DESC LIMIT 1")
                .param(showFlows).query().listOfRows().forEach(row -> {
                    Map<String, Object> page = pages.read((String) row.get("page"));
                    model.addAttribute("page", page);
                    model.addAttribute("trend", pages.write(page.get("trend")));
                    model.addAttribute("moodLine", pages.write(page.get("mood_line")));
                    if (row.get("flows") != null) {
                        model.addAttribute("flows", pages.read((String) row.get("flows")));
                    }
                });
        return "market";
    }
}
