package com.arbiter.web;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.autoconfigure.condition.ConditionalOnBooleanProperty;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.HexFormat;
import java.util.Locale;
import java.util.Optional;

/** 초대 코드를 만들고 쓴다. DB에는 코드의 해시만 남는다. */
@Service
class Invites {

    private final JdbcClient db;
    private final PasswordEncoder passwords;
    private final SecureRandom random = new SecureRandom();

    Invites(JdbcClient db, PasswordEncoder passwords) {
        this.db = db;
        this.passwords = passwords;
    }

    String create(String role, Long createdBy) {
        byte[] bytes = new byte[15];
        random.nextBytes(bytes);
        String code = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
        db.sql("INSERT INTO invites (code_hash, role, created_by, expires_at) VALUES (?, ?, ?, now() + interval '7 days')")
                .params(hash(code), role, createdBy).update();
        return code;
    }

    /** 가입한 사람이 아직 없으면 첫 팀원 초대 코드를 만든다. ARBITER 계정(V4)은 로그인할 수 없는 전략 주인이라 세지 않는다. */
    Optional<String> first() {
        long people = db.sql("SELECT count(*) FROM members WHERE email <> 'system@arbiter.invalid'").query(Long.class).single();
        return people == 0 ? Optional.of(create("TEAM", null)) : Optional.empty();
    }

    /** 코드 하나로 한 명만 가입한다. 같은 코드가 동시에 와도 UPDATE가 한 번만 성공한다. */
    @Transactional
    void join(String code, String email, String displayName, String password) {
        String hash = hash(code.strip());
        String mail = email.strip().toLowerCase(Locale.ROOT);
        if (password.getBytes(StandardCharsets.UTF_8).length > 72) {  // bcrypt가 받는 한계. 한글은 한 글자가 3바이트다
            throw new IllegalArgumentException("비밀번호가 너무 깁니다. 한글은 24자까지 사용할 수 있습니다.");
        }
        String role = db.sql("SELECT role FROM invites WHERE code_hash = ? AND used_at IS NULL AND expires_at > now() FOR UPDATE")
                .param(hash).query(String.class).optional()
                .orElseThrow(() -> new IllegalArgumentException("유효하지 않거나 이미 사용된 초대 코드입니다."));
        if (db.sql("SELECT count(*) FROM members WHERE email = ?").param(mail).query(Long.class).single() > 0) {
            throw new IllegalArgumentException("이미 가입한 이메일입니다.");
        }
        Long id = db.sql("INSERT INTO members (email, password_hash, display_name, role) VALUES (?, ?, ?, ?) RETURNING id")
                .params(mail, passwords.encode(password), displayName.strip(), role).query(Long.class).single();
        db.sql("UPDATE invites SET used_by = ?, used_at = now() WHERE code_hash = ?").params(id, hash).update();
    }

    static String hash(String code) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(code.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    @Service
    @ConditionalOnBooleanProperty("arbiter.first-invite")
    static class FirstInvite implements ApplicationRunner {

        private final Invites invites;

        FirstInvite(Invites invites) {
            this.invites = invites;
        }

        @Override
        public void run(ApplicationArguments args) {
            invites.first().ifPresent(code -> System.out.println(
                    "\n첫 팀원 초대 코드 (7일 동안, 한 번만 쓸 수 있음): " + code + "\n가입 주소: http://127.0.0.1:8710/join\n"));
        }
    }
}
