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
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;
import java.util.Map;
import java.util.Optional;

/** 모의 포트폴리오와, 판결 뒤에도 계속 굴려 보는 전략. 숫자는 작업 서버가 만든 글자를 그대로 보여 준다. */
@Controller
class PortfolioController {

    /** job: 내가 낸 전략이면 그 검증의 번호. mine이 아니고 shared도 아닌 전략은 없는 것과 같다. */
    record Strategy(long id, String name, int version, boolean shared, boolean mine, boolean joins, String verdict, boolean draft,
                    boolean followed, Long job) {
    }

    private static final String LATEST = " ORDER BY kind = 'live' DESC, as_of DESC LIMIT 1";  // 실제 추적이 있으면 연습보다 먼저

    private final JdbcClient db;
    private final Members members;
    private final JsonMapper json;

    PortfolioController(JdbcClient db, Members members, JsonMapper json) {
        this.db = db;
        this.members = members;
        this.json = json;
    }

    @GetMapping("/portfolio")
    String portfolio(Model model) {
        put(model, db.sql("SELECT page::text FROM portfolio_pages" + LATEST).query(String.class).optional());
        return "portfolio";
    }

    @GetMapping("/strategies/{id}")
    String strategy(@PathVariable long id, Authentication who, Model model) {
        model.addAttribute("s", find(members.idOf(who), id));
        put(model, db.sql("SELECT page::text FROM track_pages WHERE strategy_id = ?" + LATEST).param(id).query(String.class).optional());
        return "strategy";
    }

    /** ARBITER가 낸 전략의 판결 보고서. 회원이 낸 전략의 보고서는 낸 사람만 검증 번호로 연다. */
    @GetMapping("/strategies/{id}/report")
    String report(@PathVariable long id, Authentication who, Model model) {
        Strategy s = find(members.idOf(who), id);
        String page = db.sql("""
                SELECT page::text FROM verdict_ledger WHERE strategy_id = ? AND page IS NOT NULL ORDER BY id DESC LIMIT 1""")
                .param(id).query(String.class).optional().filter(x -> s.shared())
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        model.addAttribute("row", new Verifications.Row(0, s.name(), s.version(), "done", null, s.verdict(), s.draft(), null, null,
                true, 0, 0));
        put(model, Optional.of(page));
        return "report";
    }

    @PostMapping("/strategies/{id}/follow")
    @Transactional
    public String follow(@PathVariable long id, @RequestParam boolean on, Authentication who) {
        long member = members.idOf(who);
        find(member, id);
        db.sql(on ? "INSERT INTO follows (member_id, strategy_id) VALUES (?, ?) ON CONFLICT DO NOTHING"
                : "DELETE FROM follows WHERE member_id = ? AND strategy_id = ?").params(member, id).update();
        return "redirect:/strategies/" + id;
    }

    /** 통과한 내 전략을 모두가 보는 포트폴리오에 넣거나 뺀다. */
    @PostMapping("/strategies/{id}/joins")
    @Transactional
    public String joins(@PathVariable long id, @RequestParam boolean on, Authentication who) {
        int changed = db.sql("UPDATE strategies SET joins = ? WHERE id = ? AND owner_id = ? AND NOT shared")
                .params(on, id, members.idOf(who)).update();
        if (changed == 0) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        return "redirect:/strategies/" + id;
    }

    private Strategy find(long member, long id) {
        return db.sql("""
                SELECT s.id, s.name, s.version, s.shared, s.owner_id = ? AS mine, s.joins, l.verdict,
                       coalesce(l.draft, false) AS draft, f.member_id IS NOT NULL AS followed,
                       (SELECT max(q.id) FROM verify_queue q WHERE q.strategy_id = s.id) AS job
                FROM strategies s
                LEFT JOIN follows f ON f.strategy_id = s.id AND f.member_id = ?
                LEFT JOIN LATERAL (SELECT verdict, draft FROM verdict_ledger v WHERE v.strategy_id = s.id
                                   ORDER BY v.id DESC LIMIT 1) l ON true
                WHERE s.id = ? AND (s.shared OR s.owner_id = ?)""").params(member, member, id, member)
                .query(Strategy.class).optional().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }

    private void put(Model model, Optional<String> text) {
        text.ifPresent(t -> {
            Map<String, Object> page = json.readValue(t, new TypeReference<>() {
            });
            model.addAttribute("page", page);
            model.addAttribute("equity", json.writeValueAsString(page.get("equity")));
            model.addAttribute("drawdown", json.writeValueAsString(page.get("drawdown")));
            if (page.get("columns") instanceof List<?> names) {
                model.addAttribute("names", json.writeValueAsString(names.subList(0, 2)));
            }
        });
    }
}
