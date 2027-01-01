package com.arbiter.web;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.userdetails.User;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.core.userdetails.UsernameNotFoundException;
import org.springframework.security.crypto.factory.PasswordEncoderFactories;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;

import java.util.Locale;

@Configuration
class SecurityConfig {

    @Bean
    SecurityFilterChain filterChain(HttpSecurity http) throws Exception {
        return http
                .authorizeHttpRequests(a -> a
                        .requestMatchers("/login", "/join", "/app.css", "/fonts/**", "/error").permitAll()
                        .requestMatchers("/invites/**", "/ops").hasRole("TEAM")
                        .anyRequest().authenticated())
                .formLogin(f -> f.loginPage("/login").usernameParameter("email").defaultSuccessUrl("/market", true))
                .logout(l -> l.logoutSuccessUrl("/login"))
                .headers(h -> h.contentSecurityPolicy(c -> c.policyDirectives(
                        // 글꼴까지 모두 이 서버의 파일만 쓴다
                        "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")))
                .build();
    }

    @Bean
    PasswordEncoder passwordEncoder() {
        return PasswordEncoderFactories.createDelegatingPasswordEncoder();
    }

    @Bean
    UserDetailsService users(JdbcClient db, LoginGuard guard) {
        return email -> db.sql("SELECT email, password_hash, role FROM members WHERE email = ?")
                .param(email.strip().toLowerCase(Locale.ROOT))
                .query((rs, n) -> User.withUsername(rs.getString("email")).password(rs.getString("password_hash"))
                        .roles(rs.getString("role")).accountLocked(guard.locked(email)).build())
                .optional().orElseThrow(() -> new UsernameNotFoundException("없는 회원"));
    }
}
