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

/** 전략 내기와 내 검증 목록. */
@Controller
class StrategyController {

    /** 아직 맡기지 않은 글. */
    record Writing(long id, String text, String status) {
    }

    /** 따라가는 ARBITER의 전략. gain과 usual은 추적한 기간의 수익률과 같은 종목군의 평균이다. */
    record Followed(long id, String name, String verdict, String asOf, String gain, String usual) {
    }

    private final JdbcClient db;
    private final Members members;
    private final Verifications verifications;
    private final SpecValidator validator;
    private final JsonMapper json;
    private final int maxWaiting;

    StrategyController(JdbcClient db, Members members, Verifications verifications, SpecValidator validator, JsonMapper json,
                       @Value("${arbiter.max-waiting}") int maxWaiting) {
        this.db = db;
        this.members = members;
        this.verifications = verifications;
        this.validator = validator;
        this.json = json;
        this.maxWaiting = maxWaiting;
    }

    @GetMapping("/")
    String home(Authentication who, Model model) {
        return show(members.idOf(who), model);
    }

    @PostMapping("/strategies")
    @Transactional
    public String submit(@RequestParam String spec, Authentication who, Model model) {
        long owner = members.lock(who);
        List<String> problems = spec.length() > 40_000 ? List.of("명세가 너무 깁니다.") : validator.problems(spec);
        if (problems.isEmpty() && verifications.waiting(owner) >= maxWaiting) {
            problems = List.of("대기 중인 검증이 " + maxWaiting + "개입니다. 끝난 뒤에 다시 내 주세요.");
        }
        if (!problems.isEmpty()) {
            model.addAttribute("problems", problems);
            model.addAttribute("spec", spec);
            return show(owner, model);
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

    private String show(long owner, Model model) {
        List<Verifications.Row> rows = verifications.of(owner);
        List<Writing> writings = db.sql("""
                SELECT d.id, left(d.text, 80) AS text, d.status FROM drafts d
                WHERE d.owner_id = ? AND d.created_at > now() - interval '7 days'
                  AND NOT EXISTS (SELECT 1 FROM strategies s WHERE s.draft_id = d.id)
                  AND NOT EXISTS (SELECT 1 FROM drafts n WHERE n.owner_id = d.owner_id AND n.id > d.id AND n.text = d.text)
                ORDER BY d.id DESC LIMIT 3""").param(owner).query(Writing.class).list();
        model.addAttribute("rows", rows);
        model.addAttribute("followed", db.sql("""
                SELECT s.id, s.name, l.verdict, t.as_of::text AS as_of, t.page #>> '{metrics,0,1}' AS gain,
                       t.page #>> '{metrics,0,2}' AS usual
                FROM follows f JOIN strategies s ON s.id = f.strategy_id AND s.shared
                JOIN LATERAL (SELECT verdict FROM verdict_ledger v WHERE v.strategy_id = s.id ORDER BY v.id DESC LIMIT 1) l ON true
                LEFT JOIN LATERAL (SELECT as_of, page FROM track_pages p WHERE p.strategy_id = s.id
                                   ORDER BY kind = 'live' DESC, as_of DESC LIMIT 1) t ON true
                WHERE f.member_id = ? ORDER BY f.created_at DESC""").param(owner).query(Followed.class).list());
        model.addAttribute("writings", writings);
        model.addAttribute("moving", rows.stream().anyMatch(Verifications.Row::moving)
                || writings.stream().anyMatch(w -> w.status().equals("queued") || w.status().equals("running")));
        return "home";
    }
}
