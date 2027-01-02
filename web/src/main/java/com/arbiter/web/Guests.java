package com.arbiter.web;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;
import org.apache.catalina.connector.Connector;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.tomcat.servlet.TomcatServletWebServerFactory;
import org.springframework.boot.web.server.WebServerFactoryCustomizer;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.AuthorityUtils;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.web.context.HttpSessionSecurityContextRepository;
import org.springframework.stereotype.Component;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;

import java.time.LocalDate;
import java.util.Optional;

/** 한 사람에게만 주는 링크로 들어온 손님. 링크를 만들고 여닫는 일은 ops/guest-link.ps1이 하고, 손님이 열 수 있는 화면은 SecurityConfig가 정한다. */
@Controller
class Guests {

    static final int DRAFTS = 3;  // 글을 규칙으로 바꾸는 것은 검증 한 번에 세 번꼴까지 받는다

    record Link(String email, LocalDate until, int daily, boolean back) {
    }

    private final JdbcClient db;

    Guests(JdbcClient db) {
        this.db = db;
    }

    /** 바로 들여보내지 않고 단추를 한 번 누르게 한다. 메일이나 메신저가 미리 보기를 만들려고 링크를 열어도 들어온 것으로 세지 않는다. */
    @GetMapping("/g/{token}")
    String show(@PathVariable String token, Model model) {
        Optional<Link> link = find(token);
        model.addAttribute("link", link.orElse(null));
        return link.isPresent() ? "guest" : "forward:/closed?ended";
    }

    @PostMapping("/g/{token}")
    String enter(@PathVariable String token, HttpServletRequest request, HttpServletResponse response) {
        Link link = find(token).orElse(null);
        if (link == null) {
            return "forward:/closed?ended";
        }
        db.sql("UPDATE guest_links SET first_at = coalesce(first_at, now()), last_at = now() WHERE token_hash = ?")
                .param(Invites.hash(token)).update();
        HttpSession old = request.getSession(false);
        if (old != null) {
            old.invalidate();
        }
        var context = SecurityContextHolder.createEmptyContext();
        context.setAuthentication(UsernamePasswordAuthenticationToken.authenticated(link.email(), null,
                AuthorityUtils.createAuthorityList("ROLE_GUEST")));
        SecurityContextHolder.setContext(context);
        new HttpSessionSecurityContextRepository().saveContext(context, request, response);
        return "redirect:/market";
    }

    @RequestMapping("/closed")
    @ResponseStatus(HttpStatus.NOT_FOUND)
    String closed() {
        return "closed";
    }

    private Optional<Link> find(String token) {
        return db.sql("""
                SELECT m.email, (g.until AT TIME ZONE 'Asia/Seoul')::date AS until, g.daily, g.first_at IS NOT NULL AS back
                FROM guest_links g JOIN members m ON m.id = g.member_id
                WHERE g.token_hash = ? AND g.open AND g.until > now()""").param(Invites.hash(token)).query(Link.class).optional();
    }

    /** 화면을 열 때마다 본다. 링크를 끄거나 기간이 끝나면 들어와 있던 창도 그때부터 막힌다. */
    boolean open(String email) {
        return db.sql("""
                SELECT EXISTS (SELECT 1 FROM guest_links g JOIN members m ON m.id = g.member_id
                               WHERE m.email = ? AND g.open AND g.until > now())""").param(email).query(Boolean.class).single();
    }

    /** 손님이 오늘 맡길 수 있는 검증을 다 썼으면 그 말, 아니면 null. 회원에게는 하루 제한이 없다. */
    String verified(long member) {
        return over(member, 1, "verify_queue x JOIN strategies s ON s.id = x.strategy_id", "s.owner_id")
                .map(n -> "오늘은 검증을 " + n + "번 모두 맡겼어요. 내일 다시 맡겨 주세요.").orElse(null);
    }

    String drafted(long member) {
        return over(member, DRAFTS, "drafts x", "x.owner_id")
                .map(n -> "오늘은 글을 규칙으로 " + n + "번 모두 바꿨어요. 내일 다시 해 주세요.").orElse(null);
    }

    /** 하루는 한국 시각으로 센다. 우리 쪽 문제로 멈춘 것은 세지 않는다. */
    private Optional<Integer> over(long member, int times, String from, String owner) {
        return db.sql("""
                SELECT g.daily * %d FROM guest_links g WHERE g.member_id = ? AND g.daily * %d <= (
                    SELECT count(*) FROM %s WHERE %s = g.member_id AND x.status <> 'failed'
                      AND x.created_at >= date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') AT TIME ZONE 'Asia/Seoul')"""
                .formatted(times, times, from, owner)).param(member).query(Integer.class).optional();
    }

    /**
     * 손님만 쓰는 문. Tailscale이 밖에서 온 요청을 이 문에만 넘기므로 회원의 로그인 화면은 밖에서 보이지 않는다.
     * 밖에서는 언제나 https라서, 이 문으로 온 것은 모두 https로 보고 쿠키에 Secure를 붙인다.
     */
    @Component
    static class Door implements WebServerFactoryCustomizer<TomcatServletWebServerFactory> {

        private final int port;

        Door(@Value("${arbiter.guest-port}") int port) {
            this.port = port;
        }

        boolean used(HttpServletRequest request) {
            return port > 0 && request.getLocalPort() == port;
        }

        @Override
        public void customize(TomcatServletWebServerFactory server) {
            if (port > 0) {
                Connector door = new Connector();
                door.setProperty("address", "127.0.0.1");
                door.setPort(port);
                door.setScheme("https");
                door.setSecure(true);
                server.addAdditionalConnectors(door);
            }
        }
    }
}
