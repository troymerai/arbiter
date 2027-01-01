package com.arbiter.web;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.session.SessionInformation;
import org.springframework.security.core.session.SessionRegistry;
import org.springframework.security.core.userdetails.User;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.web.authentication.rememberme.AbstractRememberMeServices;
import org.springframework.security.web.authentication.rememberme.InvalidCookieException;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.UUID;

/**
 * 브라우저를 닫거나 웹을 다시 켜도 로그인을 유지한다. 쿠키에는 아무 뜻이 없는 글자를 넣고 DB에는 그 해시만 남긴다.
 * 쓸 때마다 30일씩 늘어나고, 로그아웃하면 그 브라우저의 것을, 비밀번호가 바뀌면 그 회원의 것을 모두 지운다.
 * 쿠키의 글자는 쓸 때마다 바꾸지 않는다. 바꾸면 창 여러 개가 한꺼번에 열릴 때 늦게 온 창이 로그아웃된다.
 */
@Component
class Logins extends AbstractRememberMeServices {

    static final String COOKIE = "arbiter-login";
    static final Duration KEEP = Duration.ofDays(30);

    private final JdbcClient db;
    private final SessionRegistry sessions;

    Logins(JdbcClient db, UserDetailsService users, SessionRegistry sessions) {
        super(UUID.randomUUID().toString(), users);
        this.db = db;
        this.sessions = sessions;
        setCookieName(COOKIE);
        setParameter("keep");
        setTokenValiditySeconds((int) KEEP.toSeconds());
        setCookieCustomizer(c -> c.setAttribute("SameSite", "Lax"));
        setUserDetailsChecker(user -> { });  // 비밀번호를 마구 넣어 생긴 잠금이 이미 로그인한 브라우저를 끊으면 안 된다
    }

    @Override
    public void loginSuccess(HttpServletRequest request, HttpServletResponse response, Authentication who) {
        forget(request);  // 같은 브라우저에 남아 있던 앞사람의 것부터 지운다
        if (!rememberMeRequested(request, getParameter())) {
            cancelCookie(request, response);
        }
        super.loginSuccess(request, response, who);
    }

    @Override
    protected void onLoginSuccess(HttpServletRequest request, HttpServletResponse response, Authentication who) {
        String token = Invites.random(32);
        db.sql("DELETE FROM logins WHERE until < now()").update();
        db.sql("INSERT INTO logins (token_hash, member_id, until) SELECT ?, id, now() + ? * interval '1 second' FROM members WHERE email = ?")
                .params(Invites.hash(token), KEEP.toSeconds(), who.getName()).update();
        setCookie(new String[]{token}, getTokenValiditySeconds(), request, response);
    }

    @Override
    protected UserDetails processAutoLoginCookie(String[] cookie, HttpServletRequest request, HttpServletResponse response) {
        String email = cookie.length != 1 ? null : db.sql("""
                        UPDATE logins l SET until = now() + ? * interval '1 second' FROM members m
                        WHERE l.token_hash = ? AND l.until > now() AND m.id = l.member_id RETURNING m.email""")
                .params(KEEP.toSeconds(), Invites.hash(cookie[0])).query(String.class).optional().orElse(null);
        if (email == null) {
            throw new InvalidCookieException("끝난 로그인");
        }
        setCookie(cookie, getTokenValiditySeconds(), request, response);
        return getUserDetailsService().loadUserByUsername(email);
    }

    @Override
    public void logout(HttpServletRequest request, HttpServletResponse response, Authentication who) {
        forget(request);
        super.logout(request, response, who);
    }

    /** 이 회원의 로그인을 모든 브라우저에서 끊는다. */
    void endAll(String email) {
        db.sql("DELETE FROM logins WHERE member_id = (SELECT id FROM members WHERE email = ?)").param(email).update();
        sessions.getAllSessions(User.withUsername(email).password("").build(), false).forEach(SessionInformation::expireNow);
    }

    private void forget(HttpServletRequest request) {
        String cookie = extractRememberMeCookie(request);
        if (cookie == null || cookie.isEmpty()) {
            return;
        }
        try {
            db.sql("DELETE FROM logins WHERE token_hash = ?").param(Invites.hash(decodeCookie(cookie)[0])).update();
        } catch (InvalidCookieException e) {
            logger.debug("읽을 수 없는 로그인 쿠키");
        }
    }
}
