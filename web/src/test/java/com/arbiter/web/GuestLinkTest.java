package com.arbiter.web;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import java.net.ServerSocket;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

import static org.assertj.core.api.Assertions.assertThat;

/** 한 사람 전용 링크. 문이 진짜로 따로 열려야 시험할 수 있어서 웹을 띄우고 밖에서 온 사람처럼 들어가 본다. */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("test")
class GuestLinkTest {

    @LocalServerPort
    int inside;
    @Value("${arbiter.guest-port}")
    int outside;
    @Value("${spring.datasource.url}")
    String url;
    @Value("${spring.datasource.password}")
    String password;
    @Autowired
    Invites invites;
    @Autowired
    JdbcClient db;

    private final HttpClient http = HttpClient.newHttpClient();

    @DynamicPropertySource
    static void door(DynamicPropertyRegistry registry) throws Exception {
        try (ServerSocket free = new ServerSocket(0)) {
            int port = free.getLocalPort();
            registry.add("arbiter.guest-port", () -> port);
        }
    }

    /** 받은 쿠키를 그대로 돌려주는 브라우저. 밖에서는 https라서 Secure 쿠키도 돌려준다. */
    private class Browser {

        private final int port;
        private final Map<String, String> cookies = new HashMap<>();
        private final List<String> given = new ArrayList<>();

        Browser(int port) {
            this.port = port;
        }

        private HttpResponse<String> send(HttpRequest.Builder request) throws Exception {
            if (!cookies.isEmpty()) {
                request.header("Cookie", cookies.entrySet().stream().map(c -> c.getKey() + "=" + c.getValue()).collect(Collectors.joining("; ")));
            }
            HttpResponse<String> got = http.send(request.build(), HttpResponse.BodyHandlers.ofString());
            for (String cookie : got.headers().allValues("Set-Cookie")) {
                given.add(cookie);
                String[] pair = cookie.split(";", 2)[0].split("=", 2);
                cookies.put(pair[0], pair[1]);
            }
            return got;
        }

        HttpResponse<String> get(String path) throws Exception {
            return send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path)));
        }

        HttpResponse<String> post(String path, String... fields) throws Exception {
            StringBuilder body = new StringBuilder();
            for (int i = 0; i < fields.length; i += 2) {
                body.append(fields[i]).append('=').append(URLEncoder.encode(fields[i + 1], StandardCharsets.UTF_8)).append('&');
            }
            return send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                    .header("Content-Type", "application/x-www-form-urlencoded").POST(HttpRequest.BodyPublishers.ofString(body.toString())));
        }

        /** 그 화면의 단추를 누른다. */
        HttpResponse<String> press(String page, String path, String... fields) throws Exception {
            var found = Pattern.compile("name=\"_csrf\" value=\"([^\"]+)\"").matcher(get(page).body());
            assertThat(found.find()).as(page).isTrue();
            List<String> all = new ArrayList<>(List.of("_csrf", found.group(1)));
            all.addAll(List.of(fields));
            return post(path, all.toArray(String[]::new));
        }
    }

    private JdbcClient owner() {
        return JdbcClient.create(new DriverManagerDataSource(url, "arbiter_owner", password));
    }

    private String link(int daily) {
        String token = Invites.random(32);
        owner().sql("""
                WITH one AS (INSERT INTO members (email, password_hash, display_name) VALUES (?, '{bcrypt}!', '손님') RETURNING id)
                INSERT INTO guest_links (member_id, token_hash, until, daily, open)
                SELECT id, ?, now() + interval '14 days', ?, true FROM one""")
                .params("guest-" + UUID.randomUUID() + "@arbiter.invalid", Invites.hash(token), daily).update();
        return token;
    }

    private void change(String token, String what) {
        owner().sql("UPDATE guest_links SET " + what + " WHERE token_hash = ?").param(Invites.hash(token)).update();
    }

    private boolean came(String token) {
        return db.sql("SELECT first_at IS NOT NULL FROM guest_links WHERE token_hash = ?").param(Invites.hash(token)).query(Boolean.class).single();
    }

    private Browser guest(String token) throws Exception {
        Browser one = new Browser(outside);
        assertThat(one.press("/g/" + token, "/g/" + token).headers().firstValue("Location")).contains("/market");
        return one;
    }

    private static String example(String name) throws Exception {
        return new ClassPathResource("examples/strategy-spec." + name + ".json").getContentAsString(StandardCharsets.UTF_8);
    }

    @Test
    void 링크_없이_주소만_알면_아무것도_볼_수_없다() throws Exception {
        Browser stranger = new Browser(outside);
        for (String path : List.of("/", "/login", "/join", "/reset", "/agree", "/market", "/market/vix", "/strategies", "/portfolio", "/ledger", "/ops",
                "/invites", "/reset-codes", "/password", "/telegram", "/app.js", "/market.js", "/closed", "/g/", "/g/wrong", "/g/a/b", "/actuator", "/%2e%2e/login")) {
            var got = stranger.get(path);
            assertThat(got.statusCode()).as(path).isIn(400, 404);
            assertThat(got.body()).as(path).doesNotContain("type=\"password\"", "코스피", "내 전략 검증");
        }
        assertThat(stranger.get("/market").body()).contains("받은 링크로 들어와 주세요");
        assertThat(stranger.get("/g/wrong").body()).contains("지금은 들어갈 수 없는 링크예요");
        assertThat(stranger.get("/market").headers().firstValue("X-Robots-Tag")).contains("noindex, nofollow");
        assertThat(stranger.get("/app.css").statusCode()).isEqualTo(200);

        String mail = UUID.randomUUID() + "@example.test";   // 비밀번호를 아는 회원도 이 문으로는 들어오지 못한다
        invites.join(invites.create("TEAM", null), mail, "시험", "test-password-1");
        db.sql("UPDATE members SET agreed = ? WHERE email = ?").params(Agreement.VERSION, mail).update();
        var tried = stranger.press("/g/" + link(1), "/login", "email", mail, "password", "test-password-1");
        assertThat(tried.statusCode()).isEqualTo(404);
        Browser member = new Browser(inside);
        assertThat(member.press("/login", "/login", "email", mail, "password", "test-password-1").headers().firstValue("Location")).contains("/market");
        assertThat(member.get("/market").statusCode()).isEqualTo(200);
        stranger.cookies.putAll(member.cookies);
        assertThat(stranger.get("/market").statusCode()).isEqualTo(404);
        assertThat(stranger.get("/ops").statusCode()).isEqualTo(404);
    }

    @Test
    void 손님은_링크로_들어와_정해_둔_화면만_쓴다() throws Exception {
        String token = link(5);
        Browser one = new Browser(outside);
        assertThat(one.get("/g/" + token).body()).contains("어서 오세요", "하루에 5번까지", "시작하기");
        assertThat(one.post("/g/" + token).statusCode()).isEqualTo(404);     // 우리 화면의 단추를 누른 것이 아니다
        assertThat(came(token)).isFalse();                                   // 미리 보기로 열어 본 것은 세지 않는다
        var entered = one.press("/g/" + token, "/g/" + token);
        assertThat(entered.statusCode()).isEqualTo(302);
        assertThat(entered.headers().firstValue("Location")).contains("/market");
        assertThat(came(token)).isTrue();
        assertThat(one.given).isNotEmpty().allSatisfy(c -> assertThat(c).contains("Secure", "HttpOnly", "SameSite=Lax"));

        for (String path : List.of("/", "/market", "/portfolio", "/portfolio/analysis", "/strategies", "/new", "/ledger", "/app.js", "/market.js")) {
            assertThat(one.get(path).statusCode()).as(path).isEqualTo(200);
        }
        assertThat(one.get("/market").body()).contains("내 전략 검증").doesNotContain("텔레그램 알림", "비밀번호 바꾸기", "로그아웃", "초대하기", "운영 상태");
        for (String path : List.of("/login", "/join", "/reset", "/agree", "/password", "/telegram", "/invites", "/ops", "/reset-codes", "/strategies/1/joins")) {
            assertThat(one.get(path).statusCode()).as(path).isEqualTo(404);
        }
        for (String path : List.of("/telegram/code", "/telegram", "/password", "/logout", "/invites", "/strategies/1/joins", "/login")) {
            assertThat(one.press("/new", path, "on", "true").statusCode()).as(path).isEqualTo(404);
        }
        assertThat(one.get("/g/" + token).body()).contains("다시 만나서 반가워요", "이어서 보기");

        Browser home = new Browser(inside);                                   // 손님의 쿠키는 회원의 문에서 쓸 수 없고, 링크도 거기서는 열리지 않는다
        home.cookies.putAll(one.cookies);
        assertThat(home.get("/telegram").statusCode()).isEqualTo(403);
        assertThat(home.get("/g/" + token).statusCode()).isEqualTo(403);
    }

    @Test
    void 끄거나_기간이_끝나면_들어와_있던_창도_닫힌다() throws Exception {
        String token = link(5);
        Browser one = guest(token);
        change(token, "open = false");
        assertThat(one.get("/market").statusCode()).isEqualTo(404);
        assertThat(one.get("/g/" + token).body()).contains("지금은 들어갈 수 없는 링크예요");
        change(token, "open = true");
        assertThat(one.get("/market").statusCode()).isEqualTo(200);
        change(token, "until = now()");
        assertThat(one.get("/market").statusCode()).isEqualTo(404);
        assertThat(one.get("/g/" + token).statusCode()).isEqualTo(404);
        assertThat(new Browser(outside).get("/g/" + token).body()).contains("지금은 들어갈 수 없는 링크예요").doesNotContain("시작하기");
    }

    @Test
    void 손님은_하루에_정해_둔_만큼만_맡기고_다시_와도_결과가_남아_있다() throws Exception {
        String token = link(1);
        Browser one = guest(token);
        String job = one.press("/new", "/strategies", "spec", example("momentum")).headers().firstValue("Location").orElseThrow();
        assertThat(job).startsWith("/verifications/");
        assertThat(one.press("/new", "/strategies", "spec", example("lowvol")).body()).contains("오늘은 검증을 1번 모두 맡겼어요");
        assertThat(one.press("/new", "/strategies", "spec", example("momentum")).headers().firstValue("Location")).contains(job + "?same");
        for (int i = 0; i < Guests.DRAFTS; i++) {
            assertThat(one.press("/new", "/drafts", "text", "많이 오른 것을 산다 " + i).headers().firstValue("Location").orElseThrow()).startsWith("/drafts/");
            owner().sql("UPDATE drafts SET status = 'ready' WHERE status = 'queued'").update();
        }
        assertThat(one.press("/new", "/drafts", "text", "하나 더").headers().firstValue("Location")).contains("/new");
        assertThat(one.get("/new").body()).contains("오늘은 글을 규칙으로 3번 모두 바꿨어요");

        Browser later = guest(token);
        assertThat(later.get(job).statusCode()).isEqualTo(200);
        assertThat(later.get("/").body()).contains("12-1 모멘텀");
        assertThat(guest(link(1)).get(job).statusCode()).isEqualTo(404);      // 다른 손님에게는 없는 것과 같다
        owner().sql("UPDATE verify_queue SET created_at = now() - interval '2 days' WHERE id = ?").param(Long.valueOf(job.replaceAll("\\D", ""))).update();
        assertThat(one.press("/new", "/strategies", "spec", example("lowvol")).headers().firstValue("Location").orElseThrow()).startsWith("/verifications/");
    }
}
