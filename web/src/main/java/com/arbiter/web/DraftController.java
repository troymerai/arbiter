package com.arbiter.web;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Controller;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.mvc.support.RedirectAttributes;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

import java.util.List;
import java.util.Map;

/** 말로 적은 전략: 글을 받아 작업 서버에 넘기고, 옮긴 규칙을 보여 주고, 확인하면 검증을 맡긴다. */
@Controller
class DraftController {

    static final int LONGEST = 1000;
    static final int LONGEST_ANSWER = 200;

    record Draft(long id, String text, String answers, String status, String proposal, long ahead, boolean busy) {

        public boolean moving() {
            return status.equals("queued") || status.equals("running");
        }
    }

    private final JdbcClient db;
    private final Members members;
    private final Verifications verifications;
    private final SpecValidator validator;
    private final JsonMapper json;
    private final Pages pages;
    private final Guests guests;
    private final int maxWaiting;

    DraftController(JdbcClient db, Members members, Verifications verifications, SpecValidator validator, JsonMapper json,
                    Pages pages, Guests guests, @Value("${arbiter.max-waiting}") int maxWaiting) {
        this.db = db;
        this.members = members;
        this.verifications = verifications;
        this.validator = validator;
        this.json = json;
        this.pages = pages;
        this.guests = guests;
        this.maxWaiting = maxWaiting;
    }

    /** 적던 것을 브라우저에 둘 때 회원을 가르는 번호. */
    @ModelAttribute("me")
    long me(Authentication who) {
        return members.idOf(who);
    }

    @PostMapping("/drafts")
    @Transactional
    public String write(@RequestParam String text, Authentication who, RedirectAttributes back) {
        String clean = text.strip();
        String problem = clean.isEmpty() ? "전략을 적어 주세요."
                : clean.length() > LONGEST ? "전략은 " + LONGEST + "자까지 적을 수 있어요." : null;
        long owner = members.lock(who);
        if (problem == null && tooMany(owner)) {
            problem = "글 " + maxWaiting + "개를 아직 규칙으로 바꾸는 중이에요. 잠시 뒤에 다시 해 주세요.";
        }
        problem = problem == null ? guests.drafted(owner) : problem;
        if (problem != null) {
            back.addFlashAttribute("problems", List.of(problem));
            back.addFlashAttribute("text", text.substring(0, Math.min(text.length(), 4 * LONGEST)));
            return "redirect:/new";
        }
        return "redirect:/drafts/" + add(owner, clean, "[]");
    }

    @GetMapping("/drafts/{id}")
    String show(@PathVariable long id, Authentication who, Model model) {
        long owner = members.idOf(who);
        Draft draft = find(owner, id);
        model.addAttribute("draft", draft);
        model.addAttribute("moving", draft.moving());
        model.addAttribute("refresh", 4);
        if (draft.proposal() != null) {
            Map<String, Object> proposal = pages.said(draft.proposal());
            model.addAttribute("proposal", proposal);
            db.sql("""
                    SELECT q.id FROM strategies s JOIN verify_queue q ON q.strategy_id = s.id
                    WHERE s.owner_id = ? AND s.rule_hash = ? AND q.status <> 'failed' ORDER BY q.id DESC LIMIT 1""")
                    .params(owner, proposal.get("rule_hash")).query(Long.class).optional()
                    .ifPresent(q -> model.addAttribute("mine", q));
        }
        return "draft";
    }

    /** 되물은 것에 답하면 처음 글과 답을 함께 새 글로 넘긴다. */
    @PostMapping("/drafts/{id}/answers")
    @Transactional
    public String answer(@PathVariable long id, HttpServletRequest form, Authentication who, RedirectAttributes back) {
        long owner = members.lock(who);
        Draft draft = find(owner, id);
        JsonNode questions = draft.proposal() == null ? json.createArrayNode() : json.readTree(draft.proposal()).path("questions");
        ArrayNode answers = json.createArrayNode();
        for (int i = 0; i < questions.size(); i++) {
            String said = form.getParameter("a" + i);
            said = said == null ? "" : said.strip();
            answers.addObject().put("question", questions.get(i).asString())
                    .put("answer", said.isEmpty() ? "알아서 해 달라" : said.substring(0, Math.min(said.length(), LONGEST_ANSWER)));
        }
        String over = guests.drafted(owner);
        if (over != null || answers.isEmpty() || tooMany(owner)) {
            back.addFlashAttribute("problems", List.of(over != null ? over : "지금은 답을 반영할 수 없어요. 잠시 뒤에 다시 해 주세요."));
            return "redirect:/drafts/" + id;
        }
        return "redirect:/drafts/" + add(owner, draft.text(), json.writeValueAsString(answers));
    }

    @PostMapping("/drafts/{id}/submit")
    @Transactional
    public String submit(@PathVariable long id, @RequestParam String name, @RequestParam(required = false) Boolean tuned,
                         Authentication who, RedirectAttributes back) {
        long owner = members.lock(who);
        Draft draft = find(owner, id);
        JsonNode proposal = draft.proposal() == null ? null : json.readTree(draft.proposal());
        if (proposal == null || !(proposal.path("spec") instanceof ObjectNode spec)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
        String title = name.strip();
        String problem = tuned == null ? "과거 차트나 수익률을 보고 정한 규칙인지 골라 주세요."
                : title.isEmpty() || title.length() > 60 ? "전략 이름은 1자에서 60자 사이로 적어 주세요."
                : verifications.waiting(owner) >= maxWaiting
                ? "검증 " + maxWaiting + "개가 아직 끝나지 않았어요. 하나가 끝나면 다시 맡겨 주세요."
                : validator.unfit(((ObjectNode) spec.deepCopy()).put("name", title).toString());
        problem = problem == null ? guests.verified(owner) : problem;
        if (problem != null) {
            back.addFlashAttribute("problems", List.of(problem));
            back.addFlashAttribute("name", title);
            return "redirect:/drafts/" + id;
        }
        String family = spec.path("family").asString();
        int version = db.sql("SELECT count(*) + 1 FROM strategies WHERE owner_id = ? AND family = ?")
                .params(owner, family).query(Integer.class).single();
        spec.put("name", title).put("tuned_on_past_results", tuned).put("version", version);
        List<String> wrong = validator.problems(spec.toString());
        if (!wrong.isEmpty()) {
            throw new IllegalStateException("작업 서버가 만든 명세가 형식에 맞지 않습니다: " + wrong);
        }
        // 글 하나로 한 번만 맡긴다. 단추를 두 번 눌러도 두 번째는 앞의 검증으로 간다
        Long strategy = db.sql("""
                        INSERT INTO strategies (owner_id, name, family, version, spec, draft_id, rule_hash)
                        VALUES (?, ?, ?, ?, ?::jsonb, ?, ?) ON CONFLICT (draft_id) DO NOTHING RETURNING id""")
                .params(owner, title, family, version, spec.toString(), id, proposal.path("rule_hash").asString())
                .query(Long.class).optional().orElse(null);
        if (strategy != null) {
            db.sql("INSERT INTO verify_queue (strategy_id) VALUES (?)").param(strategy).update();
        }
        Long job = db.sql("SELECT q.id FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id WHERE s.draft_id = ?")
                .param(id).query(Long.class).single();
        return "redirect:/verifications/" + job;
    }

    private Draft find(long owner, long id) {
        return db.sql("""
                SELECT d.id, d.text, d.answers::text AS answers, d.status, d.proposal::text AS proposal,
                       (SELECT count(*) FROM drafts w WHERE w.id < d.id AND w.status IN ('queued', 'running')) AS ahead,
                       EXISTS (SELECT 1 FROM verify_queue WHERE status = 'running') AS busy
                FROM drafts d WHERE d.owner_id = ? AND d.id = ?""").params(owner, id).query(Draft.class).optional()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }

    private boolean tooMany(long owner) {
        return db.sql("SELECT count(*) FROM drafts WHERE owner_id = ? AND status IN ('queued', 'running')").param(owner)
                .query(Long.class).single() >= maxWaiting;
    }

    private long add(long owner, String text, String answers) {
        return db.sql("INSERT INTO drafts (owner_id, text, answers) VALUES (?, ?, ?::jsonb) RETURNING id")
                .params(owner, text, answers).query(Long.class).single();
    }
}
