package com.arbiter.web;

import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Controller;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.server.ResponseStatusException;

import java.util.List;
import java.util.Map;

/** 모의 포트폴리오와, 판결 뒤에도 계속 굴려 보는 전략. 숫자는 작업 서버가 만든 글자를 그대로 보여 준다. */
@Controller
class PortfolioController {

    private final JdbcClient db;
    private final Members members;
    private final Strategies strategies;
    private final Pages pages;

    PortfolioController(JdbcClient db, Members members, Strategies strategies, Pages pages) {
        this.db = db;
        this.members = members;
        this.strategies = strategies;
        this.pages = pages;
    }

    @GetMapping("/portfolio")
    String portfolio(Model model) {
        putPortfolio(model);
        return "portfolio";
    }

    @GetMapping("/portfolio/analysis")
    String analysis(Model model) {
        putPortfolio(model);
        return "analysis";
    }

    private void putPortfolio(Model model) {  // 실제 추적이 있으면 연습보다 먼저 보인다
        db.sql("SELECT page::text FROM portfolio_pages ORDER BY kind = 'live' DESC, as_of DESC LIMIT 1").query(String.class)
                .optional().map(pages::read).ifPresent(page -> {
                    Map<String, Object> say = EasyPortfolio.of(page);
                    boolean alone = Boolean.TRUE.equals(say.get("alone"));
                    pages.put(model, "page", page, alone ? List.of("모의 포트폴리오") : List.of("모의 포트폴리오", String.valueOf(EasyMarket.list(page.get("columns")).get(1))));
                    say(model, say);
                    model.addAttribute("fall", EasyPortfolio.fall(EasyMarket.rows(page.get("metrics"))));
                });
    }

    @GetMapping("/strategies/{id}")
    String strategy(@PathVariable long id, Authentication who, Model model) {
        model.addAttribute("s", strategies.find(members.idOf(who), id));
        strategies.track(id).map(pages::read).ifPresent(page -> {
            pages.put(model, "page", page, null);
            say(model, EasyPortfolio.track(page));
        });
        return "strategy";
    }

    private static void say(Model model, Map<String, Object> say) {
        model.addAttribute("say", say);
        model.addAttribute("asOf", say.get("asOf"));
    }

    @PostMapping("/strategies/{id}/follow")
    @Transactional
    public String follow(@PathVariable long id, @RequestParam boolean on, Authentication who) {
        long member = members.idOf(who);
        strategies.find(member, id);
        db.sql(on ? "INSERT INTO follows (member_id, strategy_id) VALUES (?, ?) ON CONFLICT DO NOTHING"
                : "DELETE FROM follows WHERE member_id = ? AND strategy_id = ?").params(member, id).update();
        return "redirect:/strategies/" + id + "/report";
    }

    /** 통과한 내 전략을 모두가 보는 포트폴리오에 넣거나 뺀다. */
    @PostMapping("/strategies/{id}/joins")
    @Transactional
    public String joins(@PathVariable long id, @RequestParam boolean on, Authentication who) {
        long member = members.idOf(who);
        int changed = db.sql("UPDATE strategies SET joins = ? WHERE id = ? AND owner_id = ? AND NOT shared")
                .params(on, id, member).update();
        if (changed == 0) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        Long job = strategies.find(member, id).job();
        return job == null ? "redirect:/strategies/" + id : "redirect:/verifications/" + job;
    }
}
