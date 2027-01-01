package com.arbiter.web;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** 로그인하면 가장 먼저 보는 시장 상태. 숫자는 작업 서버가 만든 글자를 그대로 보여 준다. */
@Controller
class MarketController {

    private final JdbcClient db;
    private final Pages pages;
    private final Vix vix;
    private final boolean showFlows;

    /** 수급은 한국투자증권 약관 때문에 이 컴퓨터에서만 보인다. 밖에 공개하는 서버에서는 arbiter.market-flows를 끈다. */
    MarketController(JdbcClient db, Pages pages, Vix vix, @Value("${arbiter.market-flows}") boolean showFlows) {
        this.db = db;
        this.pages = pages;
        this.vix = vix;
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
                    if (page.get("abroad") instanceof List<?> all) {
                        model.addAttribute("abroad", all.stream().map(x -> drawn((Map<?, ?>) x)).toList());
                    }
                    if (page.get("heat") != null) {  // 히트맵이 생기기 전에 만든 화면에는 없다
                        model.addAttribute("heat", pages.write(page.get("heat")));
                    }
                    if (row.get("flows") != null) {
                        model.addAttribute("flows", pages.read((String) row.get("flows")));
                    }
                });
        model.addAttribute("vix", vix.on());
        return "market";
    }

    /** 화면이 열린 뒤에 따로 부른다. 미국 서버가 느려도 나머지는 기다리지 않는다. */
    @GetMapping("/market/vix")
    String vix(Model model) {
        model.addAttribute("gauge", drawn(vix.gauge()));
        return "market :: live";
    }

    /** 그래프가 읽을 글자를 붙인다. 빈 것은 빈 채로 돌려준다. */
    private Map<?, ?> drawn(Map<?, ?> gauge) {
        if (gauge.isEmpty()) {
            return gauge;
        }
        Map<Object, Object> out = new HashMap<>(gauge);
        out.put("names", pages.write(List.of(gauge.get("title"))));
        out.put("points", pages.write(gauge.get("line")));
        return out;
    }
}
