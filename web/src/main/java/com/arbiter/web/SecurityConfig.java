package com.arbiter.web;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpMethod;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.authentication.RememberMeAuthenticationToken;
import org.springframework.security.authorization.AuthorityAuthorizationManager;
import org.springframework.security.authorization.AuthorizationDecision;
import org.springframework.security.authorization.AuthorizationManagers;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.session.SessionRegistry;
import org.springframework.security.core.session.SessionRegistryImpl;
import org.springframework.security.core.userdetails.User;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.core.userdetails.UsernameNotFoundException;
import org.springframework.security.crypto.factory.PasswordEncoderFactories;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.access.intercept.RequestAuthorizationContext;
import org.springframework.security.web.csrf.CookieCsrfTokenRepository;
import org.springframework.security.web.csrf.CsrfAuthenticationStrategy;
import org.springframework.security.web.csrf.XorCsrfTokenRequestAttributeHandler;
import org.springframework.security.web.header.writers.StaticHeadersWriter;
import org.springframework.security.web.session.HttpSessionEventPublisher;

import java.util.Locale;

@Configuration
class SecurityConfig {

    private static final String OURS =  // 글꼴까지 모두 이 서버의 파일만 쓴다
            "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'";

    /** 요청이 진짜 우리 화면에서 왔는지 보는 표를 쿠키에 둔다. 웹을 다시 켜도 열어 둔 화면의 단추가 그대로 눌린다. */
    private static CookieCsrfTokenRepository tickets() {
        var tickets = new CookieCsrfTokenRepository();
        tickets.setCookieCustomizer(c -> c.sameSite("Lax"));
        return tickets;
    }

    private static XorCsrfTokenRequestAttributeHandler ready() {
        var ready = new XorCsrfTokenRequestAttributeHandler();
        ready.setCsrfRequestAttributeName(null);  // 긴 화면을 보내기 시작한 뒤에는 쿠키를 붙일 수 없어서 먼저 만든다
        return ready;
    }

    /** 손님의 문. 여기에 적은 화면만 열리고, 나머지는 로그인 화면까지 모두 없는 것과 같다. 회원이 이 문으로 와도 열어 주지 않는다. */
    @Bean
    @Order(1)
    SecurityFilterChain guestChain(HttpSecurity http, Guests guests, Guests.Door door) throws Exception {
        var guest = AuthorizationManagers.<RequestAuthorizationContext>allOf(AuthorityAuthorizationManager.hasRole("GUEST"),
                (who, request) -> new AuthorizationDecision(guests.open(who.get().getName())));
        return http.securityMatcher(door::used)
                .authorizeHttpRequests(a -> a
                        .requestMatchers("/g/*", "/closed", "/app.css", "/fonts/**", "/error").permitAll()
                        .requestMatchers(HttpMethod.GET, "/", "/*.js", "/market", "/market/vix", "/portfolio", "/portfolio/analysis", "/strategies",
                                "/strategies/{id:[0-9]+}", "/strategies/{id:[0-9]+}/report", "/new", "/drafts/{id:[0-9]+}",
                                "/verifications/{id:[0-9]+}", "/ledger").access(guest)
                        .requestMatchers(HttpMethod.POST, "/strategies", "/strategies/{id:[0-9]+}/follow", "/drafts",
                                "/drafts/{id:[0-9]+}/answers", "/drafts/{id:[0-9]+}/submit").access(guest)
                        .anyRequest().denyAll())
                .exceptionHandling(e -> e
                        .authenticationEntryPoint((request, response, why) -> request.getRequestDispatcher("/closed").forward(request, response))
                        .accessDeniedHandler((request, response, why) -> request.getRequestDispatcher("/closed").forward(request, response)))
                .requestCache(c -> c.disable())
                .logout(l -> l.disable())
                .csrf(c -> c.csrfTokenRepository(tickets()).csrfTokenRequestHandler(ready()))
                .headers(h -> h.contentSecurityPolicy(c -> c.policyDirectives(OURS))
                        .addHeaderWriter(new StaticHeadersWriter("X-Robots-Tag", "noindex, nofollow")))  // 검색에 나오지 않게 한다
                .build();
    }

    @Bean
    SecurityFilterChain filterChain(HttpSecurity http, Logins logins, SessionRegistry sessions) throws Exception {
        var tickets = tickets();
        var ready = ready();
        var renew = new CsrfAuthenticationStrategy(tickets);
        renew.setRequestHandler(ready);
        return http
                .authorizeHttpRequests(a -> a
                        .requestMatchers("/login", "/join", "/reset", "/app.css", "/fonts/**", "/error").permitAll()
                        .requestMatchers("/invites/**", "/ops").hasRole("TEAM")
                        .requestMatchers("/reset-codes").hasRole("OPERATOR")
                        .requestMatchers("/g/**", "/closed").denyAll()  // 손님의 링크는 손님의 문에서만 열린다
                        .anyRequest().hasAnyRole("MEMBER", "TEAM"))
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
                .headers(h -> h.contentSecurityPolicy(c -> c.policyDirectives(OURS)))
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
