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

import java.time.LocalDateTime;
import java.util.List;

/** 전략 내기, 내 대기열, 모두의 검증 기록장. 보고서 화면은 아직 없다. */
@Controller
class StrategyController {

    record Row(long id, String name, int version, String status, String verdict, boolean draft, LocalDateTime createdAt,
               String error) {
    }

    record LedgerRow(long id, String name, String family, String ruleHash, String verdict, boolean draft,
                     LocalDateTime createdAt) {
    }

    private final JdbcClient db;
    private final Members members;
    private final SpecValidator validator;
    private final JsonMapper json;
    private final int maxWaiting;

    StrategyController(JdbcClient db, Members members, SpecValidator validator, JsonMapper json,
                       @Value("${arbiter.max-waiting}") int maxWaiting) {
        this.db = db;
        this.members = members;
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
        long owner = members.idOf(who);
        List<String> problems = spec.length() > 40_000 ? List.of("명세가 너무 깁니다.") : validator.problems(spec);
        // 회원 줄을 잠가서 같은 사람이 동시에 여러 번 내도 개수 제한이 지켜진다
        db.sql("SELECT id FROM members WHERE id = ? FOR UPDATE").param(owner).query(Long.class).single();
        if (problems.isEmpty() && waiting(owner) >= maxWaiting) {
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

    @GetMapping("/ledger")
    String ledger(Model model) {
        model.addAttribute("rows", db.sql("""
                SELECT l.id, coalesce(s.name, l.report -> 'spec' ->> 'name') AS name, l.family, l.rule_hash, l.verdict,
                       l.draft, l.created_at AT TIME ZONE 'Asia/Seoul' AS created_at
                FROM verdict_ledger l LEFT JOIN strategies s ON s.id = l.strategy_id
                ORDER BY l.id DESC LIMIT 200""").query(LedgerRow.class).list());
        return "ledger";
    }

    private long waiting(long owner) {
        return db.sql("""
                SELECT count(*) FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id
                WHERE s.owner_id = ? AND q.status IN ('queued', 'running')""").param(owner).query(Long.class).single();
    }

    private String show(long owner, Model model) {
        model.addAttribute("rows", db.sql("""
                SELECT q.id, s.name, s.version, q.status, l.verdict, coalesce(l.draft, false) AS draft,
                       q.created_at AT TIME ZONE 'Asia/Seoul' AS created_at, q.error
                FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id
                LEFT JOIN LATERAL (SELECT verdict, draft FROM verdict_ledger v WHERE v.queue_id = q.id
                                   ORDER BY v.id DESC LIMIT 1) l ON true  -- 초안 뒤에 확정 판정이 더해질 수 있다
                WHERE s.owner_id = ? ORDER BY q.id DESC LIMIT 50""").param(owner).query(Row.class).list());
        return "home";
    }
}
