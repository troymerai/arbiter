package com.arbiter.web;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.autoconfigure.condition.ConditionalOnBooleanProperty;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.HexFormat;
import java.util.Optional;

/** 초대 코드를 만들고 쓴다. DB에는 코드의 해시만 남는다. */
@Service
class Invites {

    /** operator: 콘솔에 나온 첫 초대 코드로 가입하는 사람. 다른 회원의 비밀번호 코드를 만들 수 있다. */
    record Invited(String role, boolean operator) {
    }

    private static final SecureRandom RANDOM = new SecureRandom();

    private final JdbcClient db;
    private final Passwords passwords;

    Invites(JdbcClient db, Passwords passwords) {
        this.db = db;
        this.passwords = passwords;
    }

    String create(String role, Long createdBy) {
        String code = random(15);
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
        String mail = Passwords.clean(email), sealed = passwords.seal(password);
        Invited by = db.sql("""
                        SELECT role, role = 'TEAM' AND created_by IS NULL AS operator FROM invites
                        WHERE code_hash = ? AND used_at IS NULL AND expires_at > now() FOR UPDATE""")
                .param(hash).query(Invited.class).optional()
                .orElseThrow(() -> new IllegalArgumentException("이미 쓴 초대 코드이거나, 맞지 않는 코드예요."));
        if (db.sql("SELECT count(*) FROM members WHERE email = ?").param(mail).query(Long.class).single() > 0) {
            throw new IllegalArgumentException("이미 가입한 이메일이에요.");
        }
        Long id = db.sql("INSERT INTO members (email, password_hash, display_name, role, operator) VALUES (?, ?, ?, ?, ?) RETURNING id")
                .params(mail, sealed, displayName.strip(), by.role(), by.operator()).query(Long.class).single();
        db.sql("UPDATE invites SET used_by = ?, used_at = now() WHERE code_hash = ?").params(id, hash).update();
    }

    /** 주소에도 넣을 수 있는 아무 글자. */
    static String random(int size) {
        byte[] bytes = new byte[size];
        RANDOM.nextBytes(bytes);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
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
