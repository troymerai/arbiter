package com.arbiter.web;

import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.server.ResponseStatusException;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** 검증 하나의 진행 상태와 보고서, 그리고 전체 시험 횟수. */
@Controller
class ReportController {

    private final JdbcClient db;
    private final Members members;
    private final Verifications verifications;
    private final Strategies strategies;
    private final Pages pages;

    ReportController(JdbcClient db, Members members, Verifications verifications, Strategies strategies, Pages pages) {
        this.db = db;
        this.members = members;
        this.verifications = verifications;
        this.strategies = strategies;
        this.pages = pages;
    }

    @GetMapping("/verifications/{id}")
    String report(@PathVariable long id, Authentication who, Model model) {
        long member = members.idOf(who);
        // 남의 번호와 없는 번호는 똑같이 404다. 번호가 있는지도 알려 주지 않는다
        Verifications.Row row = verifications.one(member, id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        model.addAttribute("row", row);
        model.addAttribute("moving", row.moving());
        if (row.moving()) {
            model.addAttribute("stages", Verifications.STEPS);
            model.addAttribute("rule", pages.said(db.sql("""
                    SELECT r FROM strategies s JOIN drafts d ON d.id = s.draft_id,
                           jsonb_array_elements_text(d.proposal -> 'rule') WITH ORDINALITY AS x(r, n)
                    WHERE s.id = ? ORDER BY n""").param(row.strategy()).query(String.class).list()));
        } else {
            verifications.markSeen(id);
            model.addAttribute("unseen", verifications.unseen(who.getName()));  // 방금 본 것을 뺀다
        }
        return show(strategies.find(member, row.strategy()), verifications.page(id).orElse(null), model);
    }

    /** ARBITER가 낸 전략의 판결 보고서. 회원이 낸 전략의 보고서는 낸 사람만 검증 번호로 연다. */
    @GetMapping("/strategies/{id}/report")
    String shared(@PathVariable long id, Authentication who, Model model) {
        Strategies.Strategy s = strategies.find(members.idOf(who), id);
        String page = db.sql("""
                SELECT page::text FROM verdict_ledger WHERE strategy_id = ? AND page IS NOT NULL ORDER BY id DESC LIMIT 1""")
                .param(id).query(String.class).optional().filter(x -> s.shared())
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        return show(s, page, model);
    }

    private String show(Strategies.Strategy s, String text, Model model) {
        List<Strategies.Judgement> history = strategies.history(s.id());
        model.addAttribute("s", s);
        model.addAttribute("history", history);
        if (text == null) {
            return "report";
        }
        Map<String, Object> say = EasyReport.of(pages.read(text)), page = pages.said(text);
        model.addAttribute("say", say);
        pages.put(model, "page", page, List.of("이 전략", String.valueOf(say.get("bench"))));
        List<List<Object>> equity = EasyMarket.rows(page.get("equity")), metrics = new ArrayList<>(EasyMarket.rows(page.get("metrics")));
        if (!history.isEmpty()) {
            model.addAttribute("asOf", Say.day(history.getFirst().day(), LocalDate.EPOCH) + " 판정");
            if (history.getFirst().excess() != null && !metrics.isEmpty()) {
                metrics.add(1, List.of("연 초과수익", history.getFirst().excess() + "p", "-"));
            }
        }
        model.addAttribute("metrics", metrics);
        model.addAttribute("period", equity.size() < 2 ? "" : Say.day(equity.get(1).getFirst(), LocalDate.EPOCH) + "부터 "
                + Say.day(equity.getLast().getFirst(), LocalDate.EPOCH) + "까지의 기록이에요.");
        strategies.track(s.id()).map(pages::read).ifPresent(t -> {
            List<Object> first = EasyMarket.rows(t.get("metrics")).getFirst();
            model.addAttribute("trackText", ("live".equals(t.get("kind")) ? "판결 이후 " : String.valueOf(t.get("as_of")).substring(0, 4) + "년 시뮬레이션 ") + first.get(1) + ", 평균 " + first.get(2));
        });
        return "report";
    }

    @GetMapping("/ledger")
    String ledger(Model model) {
        Verifications.Totals t = verifications.totals();
        model.addAttribute("totals", t);
        long most = Math.max(Math.max(t.pass(), t.hold()), Math.max(t.reject(), 1));
        model.addAttribute("bars", List.of(bar("통과", t.pass(), most, ""), bar("보류", t.hold(), most, ""), bar("기각", t.reject(), most, "c2")));
        return "ledger";
    }

    private static List<String> bar(String name, long count, long most, String look) {
        return List.of(name, count + "번", "width:" + 100 * count / most + "%", look);
    }

    /** 모든 화면의 위쪽에 보이는 알림. */
    @ControllerAdvice
    static class Bell {

        private final Verifications verifications;

        Bell(Verifications verifications) {
            this.verifications = verifications;
        }

        @ModelAttribute("unseen")
        long unseen(Authentication who) {
            return who == null ? 0 : verifications.unseen(who.getName());
        }

        @ModelAttribute("news")
        List<Verifications.News> news(Authentication who) {
            return who == null ? List.of() : verifications.news(who.getName());
        }
    }
}
