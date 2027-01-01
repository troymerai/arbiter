package com.arbiter.web;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Component;

@Component
class Members {

    private final JdbcClient db;

    Members(JdbcClient db) {
        this.db = db;
    }

    long idOf(Authentication who) {
        return db.sql("SELECT id FROM members WHERE email = ?").param(who.getName()).query(Long.class).single();
    }

    /** 회원 줄을 잠가서 같은 사람이 동시에 여러 번 내도 개수 제한이 지켜진다. 트랜잭션 안에서 부른다. */
    long lock(Authentication who) {
        return db.sql("SELECT id FROM members WHERE email = ? FOR UPDATE").param(who.getName()).query(Long.class).single();
    }
}
