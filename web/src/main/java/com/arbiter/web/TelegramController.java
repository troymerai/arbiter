package com.arbiter.web;

import jakarta.servlet.http.HttpSession;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;

import java.security.SecureRandom;
import java.time.LocalDateTime;
import java.util.Base64;
import java.util.Set;

/** 텔레그램 개인 메시지를 신청하고, 종류를 고르고, 해제한다. 대화방을 잇고 보내는 일은 작업 서버가 한다. */
@Controller
class TelegramController {

    private static final String CODE = "telegramCode";
    private static final Set<String> MARKET = Set.of("off", "change", "daily");

    record Link(LocalDateTime linkedAt, String market, boolean verdicts, String waiting) {
    }

    private final JdbcClient db;
    private final Members members;
    private final SecureRandom random = new SecureRandom();

    TelegramController(JdbcClient db, Members members) {
        this.db = db;
        this.members = members;
    }

    @GetMapping("/telegram")
    String show(Authentication who, HttpSession session, Model model) {
        Link link = db.sql("""
                SELECT linked_at AT TIME ZONE 'Asia/Seoul' AS linked_at, market, verdicts,
                       CASE WHEN code_until > now() THEN code_hash END AS waiting
                FROM telegram_links WHERE member_id = ?""").param(members.idOf(who)).query(Link.class).optional().orElse(null);
        String bot = db.sql("SELECT username FROM telegram_bot").query(String.class).optional().orElse(null);
        model.addAttribute("bot", bot);
        model.addAttribute("link", link);
        String code = (String) session.getAttribute(CODE);
        if (bot != null && code != null && link != null && link.linkedAt() == null && Invites.hash(code).equals(link.waiting())) {
            model.addAttribute("code", code);
            model.addAttribute("moving", true);  // 이어지면 화면이 스스로 바뀐다
            model.addAttribute("refresh", 3);
        }
        return "telegram";
    }

    /** 코드 원문은 이 브라우저의 세션에만 두고 DB에는 해시만 남긴다. 한 번 쓰면 작업 서버가 지운다. */
    @PostMapping("/telegram/code")
    String code(Authentication who, HttpSession session) {
        byte[] bytes = new byte[18];
        random.nextBytes(bytes);
        String code = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
        db.sql("""
                INSERT INTO telegram_links (member_id, code_hash, code_until) VALUES (?, ?, now() + interval '10 minutes')
                ON CONFLICT (member_id) DO UPDATE SET code_hash = excluded.code_hash, code_until = excluded.code_until""")
                .params(members.idOf(who), Invites.hash(code)).update();
        session.setAttribute(CODE, code);
        return "redirect:/telegram";
    }

    @PostMapping("/telegram")
    String save(@RequestParam String market, @RequestParam(defaultValue = "false") boolean verdicts, Authentication who) {
        if (MARKET.contains(market)) {
            db.sql("UPDATE telegram_links SET market = ?, verdicts = ? WHERE member_id = ?")
                    .params(market, verdicts, members.idOf(who)).update();
        }
        return "redirect:/telegram?saved";
    }

    @PostMapping("/telegram/off")
    String off(Authentication who, HttpSession session) {
        db.sql("DELETE FROM telegram_links WHERE member_id = ?").param(members.idOf(who)).update();
        session.removeAttribute(CODE);
        return "redirect:/telegram?off";
    }
}
