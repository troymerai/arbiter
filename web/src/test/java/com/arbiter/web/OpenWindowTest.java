package com.arbiter.web;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.ActiveProfiles;

import java.net.CookieManager;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import java.util.regex.Pattern;

import static org.assertj.core.api.Assertions.assertThat;

/** 진짜로 웹을 띄워 본다. MockMvc의 csrf()는 표를 두는 곳을 바꿔 버려서 쿠키에 둔 표를 시험할 수 없다. */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("test")
class OpenWindowTest {

    @LocalServerPort
    int port;
    @Autowired
    Invites invites;
    @Autowired
    JdbcClient db;

    private final CookieManager cookies = new CookieManager();
    private final HttpClient browser = HttpClient.newBuilder().cookieHandler(cookies).build();

    private HttpResponse<String> get(String path) throws Exception {
        return browser.send(HttpRequest.newBuilder(at(path)).build(), HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> post(String path, String... fields) throws Exception {
        StringBuilder body = new StringBuilder();
        for (int i = 0; i < fields.length; i += 2) {
            body.append(fields[i]).append('=').append(URLEncoder.encode(fields[i + 1], StandardCharsets.UTF_8)).append('&');
        }
        return browser.send(HttpRequest.newBuilder(at(path)).header("Content-Type", "application/x-www-form-urlencoded")
                .POST(HttpRequest.BodyPublishers.ofString(body.toString())).build(), HttpResponse.BodyHandlers.ofString());
    }

    private URI at(String path) {
        return URI.create("http://127.0.0.1:" + port + path);
    }

    private static String ticket(HttpResponse<String> page) {
        var found = Pattern.compile("name=\"_csrf\" value=\"([^\"]+)\"").matcher(page.body());
        assertThat(found.find()).isTrue();
        return found.group(1);
    }

    private String cookie(String name) {
        return cookies.getCookieStore().getCookies().stream().filter(c -> c.getName().equals(name)).findFirst().orElseThrow().getValue();
    }

    @Test
    void 웹을_다시_켠_뒤에도_열어_둔_창의_단추가_눌린다() throws Exception {
        String mail = UUID.randomUUID() + "@example.test";
        invites.join(invites.create("MEMBER", null), mail, "시험", "test-password-1");
        db.sql("UPDATE members SET agreed = ? WHERE email = ?").params(Agreement.VERSION, mail).update();
        String before = ticket(get("/login")), old = cookie("XSRF-TOKEN");
        assertThat(post("/login", "_csrf", before, "email", mail, "password", "test-password-1", "keep", "true").headers()
                .firstValue("Location").orElseThrow()).endsWith("/market");
        String opened = ticket(get("/new"));
        assertThat(cookie("XSRF-TOKEN")).isNotEqualTo(old);          // 비밀번호로 들어오면 표를 새로 만든다
        cookies.getCookieStore().getCookies().stream().filter(c -> c.getName().equals("JSESSIONID")).toList()
                .forEach(c -> cookies.getCookieStore().remove(null, c));   // 웹을 다시 켜면 세션이 사라진다
        assertThat(get("/market").statusCode()).isEqualTo(200);     // 첫 창이 쿠키로 이어진다
        assertThat(post("/drafts", "_csrf", opened, "text", "둘째 창에서 낸 글").headers().firstValue("Location").orElseThrow()).contains("/drafts/");
        assertThat(post("/drafts", "text", "표가 없는 글").statusCode()).isEqualTo(403);
    }
}
