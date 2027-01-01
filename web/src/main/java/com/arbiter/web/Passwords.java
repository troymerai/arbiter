package com.arbiter.web;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.util.Locale;

/** 비밀번호를 바꾸거나, 잊었을 때 운영자가 만든 일회용 코드로 다시 정한다. 바꾸면 그 회원의 로그인을 모두 끊는다. */
@Service
class Passwords {

    static final int MINUTES = 30;   // 코드를 쓸 수 있는 시간. ops/reset-code.ps1도 같다
    private static final String BLOCKED = "여러 번 틀려서 잠시 막았어요. 10분 뒤에 다시 해 주세요.";

    private final JdbcClient db;
    private final PasswordEncoder encoder;
    private final LoginGuard guard;
    private final Logins logins;

    Passwords(JdbcClient db, PasswordEncoder encoder, LoginGuard guard, Logins logins) {
        this.db = db;
        this.encoder = encoder;
        this.guard = guard;
        this.logins = logins;
    }

    static String clean(String email) {
        return email.strip().toLowerCase(Locale.ROOT);
    }

    /** DB에 넣을 모양으로 바꾼다. */
    String seal(String password) {
        if (password.getBytes(StandardCharsets.UTF_8).length > 72) {  // bcrypt가 받는 한계. 한글은 한 글자가 3바이트다
            throw new IllegalArgumentException("비밀번호가 너무 길어요. 한글은 24자까지 쓸 수 있어요.");
        }
        return encoder.encode(password);
    }

    /** 회원에게 전해 줄 코드. 새로 만들면 그 회원의 앞선 코드는 쓸 수 없다. */
    @Transactional
    String code(String email, long operator) {
        // 로그인할 수 없는 계정(ARBITER와 탈퇴한 회원)의 코드는 만들지 않는다
        Long member = db.sql("SELECT id FROM members WHERE email = ? AND email NOT LIKE '%@arbiter.invalid' FOR UPDATE")
                .param(clean(email)).query(Long.class).optional()
                .orElseThrow(() -> new IllegalArgumentException("가입한 이메일이 아니에요."));
        String code = Invites.random(15);
        close(member);
        db.sql("INSERT INTO resets (code_hash, member_id, created_by, expires_at) VALUES (?, ?, ?, now() + ? * interval '1 minute')")
                .params(Invites.hash(code), member, operator, MINUTES).update();
        return code;
    }

    /** 이메일과 코드 가운데 무엇이 틀렸는지는 알려 주지 않는다. */
    @Transactional
    void reset(String email, String code, String next) {
        String mail = clean(email), tries = "reset:" + mail;
        if (guard.locked(tries)) {
            throw new IllegalArgumentException(BLOCKED);
        }
        Long member = db.sql("""
                        SELECT m.id FROM resets r JOIN members m ON m.id = r.member_id
                        WHERE r.code_hash = ? AND m.email = ? AND r.used_at IS NULL AND r.expires_at > now() FOR UPDATE""")
                .params(Invites.hash(code.strip()), mail).query(Long.class).optional().orElse(null);
        if (member == null) {
            guard.miss(tries);
            throw new IllegalArgumentException("이메일이나 코드가 맞지 않아요. 코드는 " + MINUTES + "분 동안 한 번만 쓸 수 있어요.");
        }
        save(mail, next);
        db.sql("UPDATE resets SET used_at = now() WHERE code_hash = ?").param(Invites.hash(code.strip())).update();
        close(member);
        guard.clear(tries);
        guard.clear(mail);  // 틀린 비밀번호로 막혀 있었으면 바로 로그인할 수 있게 푼다
    }

    @Transactional
    void change(String email, String now, String next) {
        String tries = "change:" + email;
        if (guard.locked(tries)) {
            throw new IllegalArgumentException(BLOCKED);
        }
        if (!encoder.matches(now, db.sql("SELECT password_hash FROM members WHERE email = ?").param(email).query(String.class).single())) {
            guard.miss(tries);
            throw new IllegalArgumentException("지금 비밀번호가 맞지 않아요.");
        }
        save(email, next);
        guard.clear(tries);
    }

    private void save(String email, String next) {
        db.sql("UPDATE members SET password_hash = ? WHERE email = ?").params(seal(next), email).update();
        logins.endAll(email);
    }

    private void close(long member) {
        db.sql("UPDATE resets SET expires_at = now() WHERE member_id = ? AND used_at IS NULL AND expires_at > now()").param(member).update();
    }
}
