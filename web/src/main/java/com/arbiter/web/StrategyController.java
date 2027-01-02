package com.arbiter.web;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Controller;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

import java.time.LocalDate;
import java.time.ZoneId;
import java.util.List;
import java.util.stream.Stream;

/** 전략 내기, 내가 낸 전략의 목록, ARBITER가 낸 전략의 목록. */
@Controller
class StrategyController {

    /** 아직 맡기지 않은 글. */
    record Writing(long id, String text, String status) {
    }

    private static final ZoneId SEOUL = ZoneId.of("Asia/Seoul");

    private final JdbcClient db;
    private final Members members;
    private final Verifications verifications;
    private final Strategies strategies;
    private final SpecValidator validator;
    private final JsonMapper json;
    private final Guests guests;
    private final int maxWaiting;

    StrategyController(JdbcClient db, Members members, Verifications verifications, Strategies strategies,
                       SpecValidator validator, JsonMapper json, Guests guests, @Value("${arbiter.max-waiting}") int maxWaiting) {
        this.db = db;
        this.members = members;
        this.verifications = verifications;
        this.strategies = strategies;
        this.validator = validator;
        this.json = json;
        this.guests = guests;
        this.maxWaiting = maxWaiting;
    }

    /** 적던 것을 브라우저에 둘 때 회원을 가르는 번호. */
    @ModelAttribute("me")
    long me(Authentication who) {
        return members.idOf(who);
    }

    @GetMapping("/")
    String home(Authentication who, Model model) {
        long owner = members.idOf(who);
        List<Verifications.Row> rows = verifications.of(owner);
        List<Writing> writings = writings(owner);
        List<Strategies.Listed> followed = strategies.shared(owner).stream().filter(Strategies.Listed::followed).toList();
        if (rows.isEmpty() && writings.isEmpty() && followed.isEmpty()) {
            return "new";   // 처음 온 회원에게는 빈 목록 대신 첫 질문을 바로 보인다
        }
        List<Verifications.Row> going = rows.stream().filter(Verifications.Row::moving).toList();
        List<Verifications.Row> done = rows.stream().filter(r -> !r.moving()).toList();
        long fresh = done.stream().filter(r -> !r.seen()).count();
        model.addAttribute("head", !going.isEmpty() ? "전략 " + going.size() + "개를 검증하고 있어요"
                : fresh > 0 ? "새 결과가 " + fresh + "개 나왔어요"
                : !done.isEmpty() ? "지금까지 전략 " + done.size() + "개를 검증했어요"
                : !writings.isEmpty() ? "맡기기 전에 확인해 주세요" : "궁금한 전략을 직접 검증해 보세요");
        model.addAttribute("lead", "주식을 고르는 방법을 정하면, 과거 시세로 정말 통했는지 확인해 드려요.");
        model.addAttribute("moving_rows", going);
        model.addAttribute("rows", done);
        model.addAttribute("writings", writings);
        model.addAttribute("followed", followed);
        model.addAttribute("moving", !going.isEmpty()
                || writings.stream().anyMatch(w -> w.status().equals("queued") || w.status().equals("running")));
        return "home";
    }

    /** 판결마다 한 묶음 */
    record Group(String verdict, String text, String note, List<Strategies.Listed> rows) {
    }

    record Period(String first, String last, LocalDate day) {
    }

    /** ARBITER가 낸 전략과 그 판결. 회원이 낸 전략은 여기에 나오지 않는다. */
    @GetMapping("/strategies")
    String strategies(Authentication who, Model model) {
        List<Strategies.Listed> rows = strategies.shared(members.idOf(who));
        long pass = rows.stream().filter(r -> r.verdict().equals("pass")).count();
        model.addAttribute("head", rows.isEmpty() ? "아직 검사한 전략이 없어요" : pass == 0 ? "통과한 전략은 아직 없어요"
                : "전략 " + rows.size() + "개 중 " + pass + "개가 통과했어요");
        Period p = db.sql("""
                SELECT min(l.page #>> '{equity,1,0}') AS first, max(l.page #>> '{equity,-1,0}') AS last,
                       (max(l.created_at) AT TIME ZONE 'Asia/Seoul')::date AS day
                FROM verdict_ledger l JOIN strategies s ON s.id = l.strategy_id WHERE s.shared""").query(Period.class).single();
        model.addAttribute("lead", rows.isEmpty() || p.first() == null ? "검사가 끝나면 여기에 보여요." : "전략 " + rows.size() + "개를 " + p.first().substring(0, 4) + "~"
                + p.last().substring(0, 4) + "년 시세로 검사했어요. 오른쪽 숫자는 평균과 비교한 1년 수익률 차이예요.");
        model.addAttribute("asOf", p.day() == null ? null : Say.day(p.day(), LocalDate.EPOCH) + " 판정");
        model.addAttribute("groups", Stream.of(
                new Group("pass", "검사를 모두 넘었어요.", "앞으로도 더 번다는 뜻은 아니에요. 분기마다 새 기록을 더해 다시 검사해요.", of(rows, "pass")),
                new Group("hold", "판단하기에 아직 부족한 점이 있어요.", "분기마다 새 기록을 더해 다시 검사해요. 검사 8가지를 모두 넘으면 통과로 바뀌어요.", of(rows, "hold")),
                new Group("reject", "꼭 넘어야 하는 검사에서 떨어졌어요.", null, of(rows, "reject"))).filter(g -> !g.rows().isEmpty()).toList());
        return "strategies";
    }

    private static List<Strategies.Listed> of(List<Strategies.Listed> rows, String verdict) {
        return rows.stream().filter(r -> r.verdict().equals(verdict)).toList();
    }

    /** from: 고쳐서 다시 낼 내 전략. draft: 고쳐 적을 글. 그때 적은 글을 채워 준다. */
    @GetMapping("/new")
    String write(@RequestParam(required = false) Long from, @RequestParam(required = false) Long draft, Authentication who, Model model) {
        if (model.containsAttribute("text")) {
            return "new";
        }
        if (from != null) {
            Strategies.Strategy s = strategies.find(members.idOf(who), from);
            model.addAttribute("text", s.mine() ? s.text() : "");
        } else if (draft != null) {
            model.addAttribute("text", db.sql("SELECT text FROM drafts WHERE owner_id = ? AND id = ?").params(members.idOf(who), draft)
                    .query(String.class).optional().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND)));
        }
        return "new";
    }

    /** picked: 하나씩 골라서 만든 명세. 틀리면 고르던 화면으로, 직접 넣은 명세가 틀리면 그 칸으로 돌려보낸다. */
    @PostMapping("/strategies")
    @Transactional
    public String submit(@RequestParam String spec, @RequestParam(defaultValue = "false") boolean picked, Authentication who, Model model) {
        long owner = members.lock(who);
        List<String> problems = spec.length() > 40_000 ? List.of("명세가 너무 길어요.") : validator.problems(spec);
        if (problems.isEmpty() && validator.unfit(spec) != null) {
            problems = List.of(validator.unfit(spec));
        }
        ObjectNode node = problems.isEmpty() ? (ObjectNode) json.readTree(spec) : null;
        if (node != null) {
            // 같은 규칙을 이미 맡겼으면 줄을 또 세우지 않고 그 검증을 보여 준다
            Long same = db.sql("""
                            SELECT q.id FROM strategies s JOIN verify_queue q ON q.strategy_id = s.id
                            WHERE s.owner_id = ? AND s.spec -> 'rule' = ?::jsonb AND s.spec -> 'universe' = ?::jsonb
                              AND q.status <> 'failed' ORDER BY q.id DESC LIMIT 1""")
                    .params(owner, node.path("rule").toString(), node.path("universe").toString()).query(Long.class).optional().orElse(null);
            if (same != null) {
                return "redirect:/verifications/" + same + "?same";
            }
            if (verifications.waiting(owner) >= maxWaiting) {
                problems = List.of("검증 " + maxWaiting + "개가 아직 끝나지 않았어요. 하나가 끝나면 다시 맡겨 주세요.");
            } else if (guests.verified(owner) instanceof String over) {
                problems = List.of(over);
            }
        }
        if (!problems.isEmpty()) {
            model.addAttribute("problems", problems);
            model.addAttribute("spec", spec);
            model.addAttribute("picked", picked ? true : null);
            return "new";
        }
        // 계열은 보낸 값을 믿지 않는다. 작업 서버가 규칙을 보고 정해 기록장에 적는다(family.py)
        int version = db.sql("""
                        SELECT count(*) + 1 FROM strategies WHERE owner_id = ? AND spec #> '{rule,by}' ->> 'kind' = ?
                          AND spec #>> '{rule,order}' = ?""")
                .params(owner, node.path("rule").path("by").path("kind").asString(""), node.path("rule").path("order").asString(""))
                .query(Integer.class).single();
        node.put("name", node.path("name").asString().strip()).put("source", "human").put("version", version)
                .put("rule_fixed_on", LocalDate.now(SEOUL).toString());
        Long id = db.sql("""
                        INSERT INTO strategies (owner_id, name, family, version, spec)
                        VALUES (?, ?, ?, ?, ?::jsonb) RETURNING id""")
                .params(owner, node.path("name").asString(), node.path("family").asString(), version, node.toString())
                .query(Long.class).single();
        Long job = db.sql("INSERT INTO verify_queue (strategy_id) VALUES (?) RETURNING id").param(id).query(Long.class).single();
        return "redirect:/verifications/" + job;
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
