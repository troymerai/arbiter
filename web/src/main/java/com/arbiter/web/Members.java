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
}
