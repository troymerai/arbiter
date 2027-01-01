package com.arbiter.web;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** 로그인하면 가장 먼저 보는 시장 상태. 숫자는 작업 서버가 만든 글자이고, 쉬운 문장은 EasyMarket이 그 숫자에서 만든다. */
@Controller
class MarketController {

    private final JdbcClient db;
    private final Pages pages;
    private final Vix vix;
    private final EasyWords easy;
    private final boolean showFlows;

    /** 수급은 한국투자증권 약관 때문에 이 컴퓨터에서만 보인다. 밖에 공개하는 서버에서는 arbiter.market-flows를 끈다. */
    MarketController(JdbcClient db, Pages pages, Vix vix, EasyWords easy, @Value("${arbiter.market-flows}") boolean showFlows) {
        this.db = db;
        this.pages = pages;
        this.vix = vix;
        this.easy = easy;
        this.showFlows = showFlows;
    }

    @GetMapping("/market")
    String market(Model model) {
        db.sql("SELECT page::text, CASE WHEN ? THEN flows::text END AS flows FROM market_pages ORDER BY as_of DESC LIMIT 1")
                .param(showFlows).query().listOfRows().forEach(row -> {
                    Map<String, Object> page = pages.read((String) row.get("page"));
                    Map<String, Object> flows = row.get("flows") == null ? null : pages.read((String) row.get("flows"));
                    Map<String, Object> say = EasyMarket.of(page, flows);
                    model.addAttribute("page", page);
                    model.addAttribute("flows", flows);
                    model.addAttribute("say", say);
                    model.addAttribute("asOf", say.get("day") + " 장 마감 기준");
                    model.addAttribute("trend", pages.write(page.get("trend")));
                    model.addAttribute("moodLine", pages.write(page.get("mood_line")));
                    if (page.get("abroad") instanceof List<?> all) {
                        model.addAttribute("abroad", all.stream().map(x -> drawn((Map<?, ?>) x)).toList());
                    }
                    Map<String, Object> data = new HashMap<>();  // 지도와 순위는 누를 때마다 바뀌므로 화면에서 그린다
                    data.put("day", say.get("day"));
                    data.put("markets", page.get("sectors"));
                    data.put("heat", page.get("heat"));          // 히트맵이 생기기 전에 만든 화면에는 없다
                    data.put("flows", flows == null ? null : flows.get("sectors"));
                    data.put("names", easy.sectors());
                    data.put("etfs", page.get("etfs"));
                    data.put("ranks", page.get("etf_ranks"));
                    data.put("bought", flows == null ? null : flows.get("etf_ranks"));
                    data.put("what", easy.etfs());
                    model.addAttribute("data", pages.write(data));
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

    /** 그래프가 읽을 글자와 쉬운 문장을 붙인다. 빈 것은 빈 채로 돌려준다. */
    private Map<?, ?> drawn(Map<?, ?> gauge) {
        if (gauge.isEmpty()) {
            return gauge;
        }
        double value = Say.number(gauge.get("value"));
        Map<Object, Object> out = new HashMap<>(gauge);
        out.put("names", pages.write(List.of(gauge.get("title"))));
        out.put("points", pages.write(gauge.get("line")));
        out.put("day", Say.day(gauge.get("as_of")));
        out.put("calm", "미국 시장은 평소보다 " + (value < 0 ? "안정적이에요" : value > 0 ? "불안해요" : "조용하지도 불안하지도 않아요"));
        out.put("at", "left:" + Math.max(3, Math.min(97, 50 + value * 10)) + "%");
        return out;
    }
}
