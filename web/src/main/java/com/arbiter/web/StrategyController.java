package com.arbiter.web;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Controller;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;

/** 전략 내기, 내가 낸 전략의 목록, ARBITER가 낸 전략의 목록. */
@Controller
class StrategyController {

    /** 아직 맡기지 않은 글. */
    record Writing(long id, String text, String status) {
    }

    private final JdbcClient db;
    private final Members members;
    private final Verifications verifications;
    private final Strategies strategies;
    private final SpecValidator validator;
    private final JsonMapper json;
    private final int maxWaiting;

    StrategyController(JdbcClient db, Members members, Verifications verifications, Strategies strategies,
                       SpecValidator validator, JsonMapper json, @Value("${arbiter.max-waiting}") int maxWaiting) {
        this.db = db;
        this.members = members;
        this.verifications = verifications;
        this.strategies = strategies;
        this.validator = validator;
        this.json = json;
        this.maxWaiting = maxWaiting;
    }

    @GetMapping("/")
    String home(Authentication who, Model model) {
        long owner = members.idOf(who);
        List<Verifications.Row> rows = verifications.of(owner);
        List<Writing> writings = writings(owner);
        model.addAttribute("rows", rows);
        model.addAttribute("writings", writings);
        model.addAttribute("followed", strategies.shared(owner).stream().filter(Strategies.Listed::followed).toList());
        model.addAttribute("moving", rows.stream().anyMatch(Verifications.Row::moving)
                || writings.stream().anyMatch(w -> w.status().equals("queued") || w.status().equals("running")));
        return "home";
    }

    /** ARBITER가 낸 전략과 그 판결. 회원이 낸 전략은 여기에 나오지 않는다. */
    @GetMapping("/strategies")
    String strategies(Authentication who, Model model) {
        model.addAttribute("rows", strategies.shared(members.idOf(who)));
        return "strategies";
    }

    /** from: 고쳐서 다시 낼 내 전략. 그때 적은 글을 채워 준다. */
    @GetMapping("/new")
    String write(@RequestParam(required = false) Long from, Authentication who, Model model) {
        if (from != null && !model.containsAttribute("text")) {
            Strategies.Strategy s = strategies.find(members.idOf(who), from);
            model.addAttribute("text", s.mine() ? s.text() : "");
        }
        return "new";
    }

    @PostMapping("/strategies")
    @Transactional
    public String submit(@RequestParam String spec, Authentication who, Model model) {
        long owner = members.lock(who);
        List<String> problems = spec.length() > 40_000 ? List.of("명세가 너무 깁니다.") : validator.problems(spec);
        if (problems.isEmpty() && verifications.waiting(owner) >= maxWaiting) {
            problems = List.of("대기 중인 검증이 " + maxWaiting + "개입니다. 완료된 후 다시 요청해 주세요.");
        }
        if (!problems.isEmpty()) {
            model.addAttribute("problems", problems);
            model.addAttribute("spec", spec);
            return "new";
        }
        JsonNode node = json.readTree(spec);
        Long id = db.sql("""
                        INSERT INTO strategies (owner_id, name, family, version, spec)
                        VALUES (?, ?, ?, ?, ?::jsonb) RETURNING id""")
                .params(owner, node.path("name").asString(), node.path("family").asString(),
                        node.path("version").asInt(1), spec).query(Long.class).single();
        db.sql("INSERT INTO verify_queue (strategy_id) VALUES (?)").param(id).update();
        return "redirect:/?sent";
    }

    private List<Writing> writings(long owner) {
        return db.sql("""
                SELECT d.id, left(d.text, 80) AS text, d.status FROM drafts d
                WHERE d.owner_id = ? AND d.created_at > now() - interval '7 days'
                  AND NOT EXISTS (SELECT 1 FROM strategies s WHERE s.draft_id = d.id)
                  AND NOT EXISTS (SELECT 1 FROM drafts n WHERE n.owner_id = d.owner_id AND n.id > d.id AND n.text = d.text)
                ORDER BY d.id DESC LIMIT 3""").param(owner).query(Writing.class).list();
    }
}
