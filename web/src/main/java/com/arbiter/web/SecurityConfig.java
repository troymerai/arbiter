package com.arbiter.web;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.authentication.RememberMeAuthenticationToken;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.session.SessionRegistry;
import org.springframework.security.core.session.SessionRegistryImpl;
import org.springframework.security.core.userdetails.User;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.core.userdetails.UsernameNotFoundException;
import org.springframework.security.crypto.factory.PasswordEncoderFactories;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.csrf.CookieCsrfTokenRepository;
import org.springframework.security.web.csrf.CsrfAuthenticationStrategy;
import org.springframework.security.web.csrf.XorCsrfTokenRequestAttributeHandler;
import org.springframework.security.web.session.HttpSessionEventPublisher;

import java.util.Locale;

@Configuration
class SecurityConfig {

    @Bean
    SecurityFilterChain filterChain(HttpSecurity http, Logins logins, SessionRegistry sessions) throws Exception {
        // 요청이 진짜 우리 화면에서 왔는지 보는 표를 쿠키에 둔다. 웹을 다시 켜도 열어 둔 화면의 단추가 그대로 눌린다
        var tickets = new CookieCsrfTokenRepository();
        tickets.setCookieCustomizer(c -> c.sameSite("Lax"));
        var ready = new XorCsrfTokenRequestAttributeHandler();
        ready.setCsrfRequestAttributeName(null);  // 긴 화면을 보내기 시작한 뒤에는 쿠키를 붙일 수 없어서 먼저 만든다
        var renew = new CsrfAuthenticationStrategy(tickets);
        renew.setRequestHandler(ready);
        return http
                .authorizeHttpRequests(a -> a
                        .requestMatchers("/login", "/join", "/reset", "/app.css", "/fonts/**", "/error").permitAll()
                        .requestMatchers("/invites/**", "/ops").hasRole("TEAM")
                        .requestMatchers("/reset-codes").hasRole("OPERATOR")
                        .anyRequest().authenticated())
                .formLogin(f -> f.loginPage("/login").usernameParameter("email").defaultSuccessUrl("/market", true))
                .rememberMe(r -> r.rememberMeServices(logins).key(logins.getKey()))
                .sessionManagement(s -> s.maximumSessions(-1).sessionRegistry(sessions).expiredUrl("/login?changed"))
                .csrf(c -> c.csrfTokenRepository(tickets).csrfTokenRequestHandler(ready)
                        // 표는 비밀번호로 들어올 때만 새로 만든다. 쿠키로 이어질 때도 바꾸면 함께 열어 둔 다른 창의 단추가 막힌다
                        .sessionAuthenticationStrategy((who, request, response) -> {
                            if (!(who instanceof RememberMeAuthenticationToken)) {
                                renew.onAuthentication(who, request, response);
                            }
                        }))
                .logout(l -> l.logoutSuccessUrl("/login"))
                .headers(h -> h.contentSecurityPolicy(c -> c.policyDirectives(
                        // 글꼴까지 모두 이 서버의 파일만 쓴다
                        "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")))
                .build();
    }

    /** 지금 열려 있는 로그인. 비밀번호가 바뀌면 여기에서 찾아 끊는다. */
    @Bean
    SessionRegistry sessions() {
        return new SessionRegistryImpl();
    }

    @Bean
    HttpSessionEventPublisher sessionEvents() {
        return new HttpSessionEventPublisher();
    }

    @Bean
    PasswordEncoder passwordEncoder() {
        return PasswordEncoderFactories.createDelegatingPasswordEncoder();
    }

    @Bean
    UserDetailsService users(JdbcClient db, LoginGuard guard) {
        return email -> db.sql("SELECT email, password_hash, role, operator FROM members WHERE email = ?")
                .param(email.strip().toLowerCase(Locale.ROOT))
                .query((rs, n) -> User.withUsername(rs.getString("email")).password(rs.getString("password_hash"))
                        .roles(rs.getBoolean("operator") ? new String[]{rs.getString("role"), "OPERATOR"} : new String[]{rs.getString("role")})
                        .accountLocked(guard.locked(email)).build())
                .optional().orElseThrow(() -> new UsernameNotFoundException("없는 회원"));
    }
}
