package com.arbiter.web;

import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.datasource.SingleConnectionDataSource;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.ui.ExtendedModelMap;
import org.springframework.web.util.HtmlUtils;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicReference;
import java.util.regex.Pattern;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.not;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.csrf;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.redirectedUrl;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** 진짜 PostgreSQL의 arbiter_test에서 돈다. */
@SpringBootTest
@AutoConfigureMockMvc
@ActiveProfiles("test")
class WebFlowTest {

    @Autowired
    MockMvc mvc;
    @Autowired
    JdbcClient db;
    @Autowired
    Invites invites;
    @Autowired
    Wording wording;
    @Autowired
    Pages pages;
    @Value("${spring.datasource.url}")
    String url;
    @Value("${spring.datasource.password}")
    String password;

    private String mail() {
        return UUID.randomUUID() + "@example.test";
    }

    private void join(String code, String mail, String expected) throws Exception {
        mvc.perform(post("/join").with(csrf()).param("code", code).param("email", mail).param("displayName", "시험")
                .param("password", "test-password-1")).andExpect(expected == null
                ? redirectedUrl("/login?joined") : content().string(containsString(expected)));
    }

    private MockHttpSession login(String mail) throws Exception {
        return (MockHttpSession) mvc.perform(post("/login").with(csrf()).param("email", mail).param("password", "test-password-1"))
                .andExpect(redirectedUrl("/market")).andReturn().getRequest().getSession();
    }

    private MockHttpSession member(String role) throws Exception {
        String mail = mail();
        join(invites.create(role, null), mail, null);
        MockHttpSession who = login(mail);
        mvc.perform(post("/agree").with(csrf()).session(who).param("ok", "true")).andExpect(redirectedUrl("/market"));
        return who;
    }

    private String example(String name) throws Exception {
        return new ClassPathResource("examples/strategy-spec." + name + ".json").getContentAsString(StandardCharsets.UTF_8);
    }

    private JdbcClient as(String role) {
        return JdbcClient.create(new DriverManagerDataSource(url, role, password));
    }

    @Test
    void 로그인하지_않으면_로그인_화면으로_보낸다() throws Exception {
        for (String path : new String[]{"/", "/market", "/telegram", "/ledger", "/invites", "/portfolio", "/portfolio/analysis", "/strategies", "/strategies/1", "/new"}) {
            mvc.perform(get(path)).andExpect(redirectedUrl("/login"));
        }
        mvc.perform(get("/login")).andExpect(status().isOk()).andExpect(content().string(containsString("초대 코드로 가입하기")));
    }

    @Test
    void 글꼴은_로그인_전에도_이_서버에서_받고_밖의_주소는_쓰지_않는다() throws Exception {
        byte[] font = mvc.perform(get("/fonts/PretendardVariable.woff2")).andExpect(status().isOk())
                .andExpect(header().string("Cache-Control", "max-age=31536000")).andReturn().getResponse().getContentAsByteArray();
        assertThat(font).isEqualTo(new ClassPathResource("static/fonts/PretendardVariable.woff2").getContentAsByteArray()).hasSize(2057688);
        mvc.perform(get("/fonts/LICENSE.txt")).andExpect(content().string(containsString("SIL Open Font License")));
        mvc.perform(get("/login")).andExpect(header().string("Content-Security-Policy", not(containsString("http"))))
                .andExpect(content().string(not(containsString("//cdn."))));
    }

    @Test
    void 초대_코드는_한_번만_쓸_수_있다() throws Exception {
        join("없는-코드", mail(), "이미 사용된 초대 코드");
        String code = invites.create("MEMBER", null);
        join(code, mail(), null);
        join(code, mail(), "이미 사용된 초대 코드");
        assertThat(db.sql("SELECT count(*) FROM invites WHERE code_hash = ?").param(code).query(Long.class).single()).isZero();
        String old = invites.create("MEMBER", null);
        as("arbiter_owner").sql("UPDATE invites SET expires_at = now() - interval '1 minute' WHERE code_hash = ?")
                .param(Invites.hash(old)).update();
        join(old, mail(), "이미 사용된 초대 코드");
        mvc.perform(post("/join").with(csrf()).param("code", invites.create("MEMBER", null)).param("email", mail())
                        .param("displayName", "시험").param("password", "가".repeat(25)))
                .andExpect(content().string(containsString("비밀번호가 너무 깁니다")));
    }

    @Test
    void 가입한_사람이_없을_때만_첫_초대_코드를_만든다() {
        var one = new SingleConnectionDataSource(url, "arbiter_owner", password, true);
        try {
            JdbcClient empty = JdbcClient.create(one);  // 이 연결에서만 보이는 빈 표로, 막 만든 DB를 흉내 낸다
            empty.sql("CREATE TEMP TABLE members (LIKE public.members INCLUDING ALL)").update();
            empty.sql("CREATE TEMP TABLE invites (LIKE public.invites INCLUDING ALL)").update();
            String add = "INSERT INTO members (email, password_hash, display_name) SELECT ?, password_hash, display_name "
                    + "FROM public.members WHERE email = 'system@arbiter.invalid'";
            assertThat(empty.sql(add).param("system@arbiter.invalid").update()).isOne();
            Invites fresh = new Invites(empty, null);
            assertThat(fresh.first()).isPresent();
            empty.sql(add).param(mail()).update();
            assertThat(fresh.first()).isEmpty();
        } finally {
            one.destroy();
        }
    }

    @Test
    void 팀원만_초대할_수_있다() throws Exception {
        mvc.perform(post("/invites").with(csrf()).session(member("MEMBER"))).andExpect(status().isForbidden());
        MockHttpSession team = member("TEAM");
        mvc.perform(post("/invites").with(csrf()).session(team)).andExpect(content().string(containsString("발급된 코드")));
        mvc.perform(post("/invites").session(team)).andExpect(status().isForbidden());  // CSRF 표가 없으면 거절
    }

    @Test
    void 안내에_동의하기_전에는_다른_화면을_못_쓴다() throws Exception {
        String mail = mail();
        join(invites.create("MEMBER", null), mail, null);
        MockHttpSession who = login(mail);
        for (String path : new String[]{"/", "/market", "/portfolio", "/strategies", "/new", "/ledger", "/telegram"}) {
            mvc.perform(get(path).session(who)).andExpect(redirectedUrl("/agree"));
        }
        mvc.perform(post("/strategies").with(csrf()).session(who).param("spec", example("momentum")))
                .andExpect(redirectedUrl("/agree"));
        mvc.perform(get("/agree").session(who)).andExpect(content().string(containsString("투자 자문이 아니며")));
        mvc.perform(post("/agree").with(csrf()).session(who)).andExpect(redirectedUrl("/agree?need"));
        mvc.perform(post("/agree").with(csrf()).session(who).param("ok", "true")).andExpect(redirectedUrl("/market"));
        mvc.perform(get("/").session(who)).andExpect(status().isOk());
        assertThat(db.sql("SELECT agreed_at IS NOT NULL FROM members WHERE email = ?").param(mail).query(Boolean.class).single())
                .isTrue();
        mvc.perform(get("/").session(login(mail))).andExpect(status().isOk());  // 다음에 들어올 때는 묻지 않는다
    }

    @Test
    void 비밀번호를_열_번_틀리면_잠시_막는다() throws Exception {
        String mail = mail();
        join(invites.create("MEMBER", null), mail, null);
        for (int i = 0; i < LoginGuard.TRIES; i++) {
            mvc.perform(post("/login").with(csrf()).param("email", mail).param("password", "wrong-password"))
                    .andExpect(redirectedUrl("/login?error"));
        }
        mvc.perform(post("/login").with(csrf()).param("email", mail.toUpperCase()).param("password", "test-password-1"))
                .andExpect(redirectedUrl("/login?error"));
        member("MEMBER");  // 다른 사람은 들어올 수 있다
    }

    @Test
    void 운영_기록은_팀원만_본다() throws Exception {
        mvc.perform(get("/ops").session(member("MEMBER"))).andExpect(status().isForbidden());
        as("arbiter_worker").sql("INSERT INTO beats (name, note) VALUES ('worker', '일감을 기다리는 중') "
                + "ON CONFLICT (name) DO UPDATE SET at = now(), ok = true, note = excluded.note").update();
        as("arbiter_owner").sql("INSERT INTO beats (name, at) VALUES ('backup', now() - interval '3 days') "
                + "ON CONFLICT (name) DO UPDATE SET at = excluded.at, ok = true").update();
        mvc.perform(get("/ops").session(member("TEAM"))).andExpect(status().isOk())
                .andExpect(content().string(containsString("일감을 기다리는 중")))
                .andExpect(content().string(containsString("응답 없음")));
    }

    @Test
    void 낸_전략은_대기열에_들어가고_남에게는_안_보인다() throws Exception {
        MockHttpSession one = member("MEMBER");
        for (String name : new String[]{"momentum", "lowvol", "high250"}) {
            mvc.perform(post("/strategies").with(csrf()).session(one).param("spec", example(name))).andExpect(redirectedUrl("/?sent"));
        }
        mvc.perform(get("/").session(one)).andExpect(content().string(containsString("12-1 모멘텀")))
                .andExpect(content().string(containsString("대기 중입니다")));
        mvc.perform(post("/strategies").with(csrf()).session(one).param("spec", example("reversal")))
                .andExpect(content().string(containsString("대기 중인 검증이 3개입니다")));
        mvc.perform(get("/").session(member("MEMBER"))).andExpect(content().string(not(containsString("12-1 모멘텀"))));
    }

    @Test
    void 끝난_검증에는_마지막_판정이_보인다() throws Exception {
        MockHttpSession one = member("MEMBER");
        mvc.perform(post("/strategies").with(csrf()).session(one).param("spec", example("momentum")));
        JdbcClient worker = as("arbiter_worker");
        long job = worker.sql("SELECT max(id) FROM verify_queue").query(Long.class).single();
        worker.sql("UPDATE verify_queue SET status = 'done' WHERE id = ?").param(job).update();
        String add = """
                INSERT INTO verdict_ledger (queue_id, strategy_id, rule_hash, family, verdict, draft, report, result)
                SELECT id, strategy_id, 'x', 'momentum', ?, ?, '{}', '{}' FROM verify_queue WHERE id = ?""";
        worker.sql(add).params("hold", true, job).update();
        mvc.perform(get("/").session(one)).andExpect(content().string(containsString(">보류<")))
                .andExpect(content().string(containsString("잠정")));
        worker.sql(add).params("reject", false, job).update();
        mvc.perform(get("/").session(one)).andExpect(content().string(containsString("기각")))
                .andExpect(content().string(not(containsString(">보류<")))).andExpect(content().string(not(containsString("잠정"))));
    }

    /** 작업 서버가 하는 일을 흉내 낸다: 글을 옮긴 제안을 적어 넣는다. */
    private void proposed(String path, String proposal) {
        as("arbiter_worker").sql("UPDATE drafts SET status = 'ready', proposal = ?::jsonb WHERE id = ?")
                .params(proposal, Long.valueOf(path.substring(path.lastIndexOf('/') + 1))).update();
    }

    private String proposal() throws Exception {
        return new ClassPathResource("examples/proposal.fake.json").getContentAsString(StandardCharsets.UTF_8);
    }

    private String write(MockHttpSession who, String text) throws Exception {
        return mvc.perform(post("/drafts").with(csrf()).session(who).param("text", text)).andExpect(status().is3xxRedirection())
                .andReturn().getResponse().getRedirectedUrl();
    }

    @Test
    void 말로_적은_전략을_확인하고_맡긴다() throws Exception {
        MockHttpSession one = member("MEMBER");
        String draft = write(one, "신고가에 사서 <b>한 달</b> 뒤에 판다");
        mvc.perform(get(draft).session(one)).andExpect(content().string(containsString("전략 분석 중")))
                .andExpect(content().string(containsString("&lt;b&gt;한 달"))).andExpect(content().string(containsString("refresh.js")));
        mvc.perform(get("/").session(one)).andExpect(content().string(containsString("분석 중")));
        mvc.perform(post(draft + "/submit").with(csrf()).session(one).param("name", "이름").param("tuned", "false"))
                .andExpect(status().isConflict());  // 아직 옮기지 않았다
        proposed(draft, proposal());
        mvc.perform(get(draft).session(one)).andExpect(content().string(containsString("기본값으로 바로 검증할 수도 있습니다")))
                .andExpect(content().string(containsString("신고가 돌파"))).andExpect(content().string(containsString("며칠 동안의 신고가인가?")));

        mvc.perform(post(draft + "/submit").with(csrf()).session(one).param("name", "내 전략")).andExpect(redirectedUrl(draft));
        String made = mvc.perform(post(draft + "/submit").with(csrf()).session(one).param("name", "내 전략").param("tuned", "true"))
                .andReturn().getResponse().getRedirectedUrl();
        assertThat(made).startsWith("/verifications/");
        mvc.perform(post(draft + "/submit").with(csrf()).session(one).param("name", "또").param("tuned", "false"))
                .andExpect(redirectedUrl(made));  // 단추를 두 번 눌러도 검증은 하나다
        String spec = db.sql("SELECT s.spec::text FROM strategies s JOIN verify_queue q ON q.strategy_id = s.id WHERE q.id = ?")
                .param(Long.valueOf(made.substring(15))).query(String.class).single();
        JsonNode node = JsonMapper.shared().readTree(spec);
        assertThat(node.path("name").asString()).isEqualTo("내 전략");
        assertThat(node.path("tuned_on_past_results").asBoolean()).isTrue();

        String again = write(one, "말만 바꾼 같은 규칙");
        proposed(again, proposal());
        mvc.perform(get(again).session(one)).andExpect(content().string(containsString("이미 제출한 전략입니다")))
                .andExpect(content().string(containsString(made)));
    }

    @Test
    void 답을_넣으면_처음_글과_함께_다시_옮긴다() throws Exception {
        MockHttpSession one = member("MEMBER");
        String draft = write(one, "신고가에 산다");
        proposed(draft, proposal());
        String next = mvc.perform(post(draft + "/answers").with(csrf()).session(one).param("a0", "100일"))
                .andReturn().getResponse().getRedirectedUrl();
        assertThat(next).startsWith("/drafts/").isNotEqualTo(draft);
        String answers = db.sql("SELECT answers::text FROM drafts WHERE id = ?").param(Long.valueOf(next.substring(8)))
                .query(String.class).single();
        assertThat(answers).contains("며칠 동안의 신고가인가?").contains("100일");
    }

    @Test
    void 남의_글은_볼_수도_맡길_수도_없다() throws Exception {
        String draft = write(member("MEMBER"), "신고가에 산다");
        proposed(draft, proposal());
        MockHttpSession other = member("TEAM");
        mvc.perform(get(draft).session(other)).andExpect(status().isNotFound());
        for (String to : new String[]{"/answers", "/submit"}) {
            mvc.perform(post(draft + to).with(csrf()).session(other).param("name", "x").param("tuned", "false"))
                    .andExpect(status().isNotFound());
        }
    }

    @Test
    void 못_옮기는_전략은_이유를_보이고_맡길_수_없다() throws Exception {
        MockHttpSession one = member("MEMBER");
        String draft = write(one, "뉴스가 좋으면 산다");
        proposed(draft, """
                {"name":"뉴스","spec":null,"rule_hash":null,"rule":[],"interpretations":[],"questions":[],
                 "unsupported":["뉴스는 읽을 수 없다."],"family_text":"","trials":0}""");
        mvc.perform(get(draft).session(one)).andExpect(content().string(containsString("뉴스는 읽을 수 없다.")))
                .andExpect(content().string(not(containsString("검증 요청"))));
        mvc.perform(post(draft + "/submit").with(csrf()).session(one).param("name", "x").param("tuned", "false"))
                .andExpect(status().isConflict());
        for (String bad : new String[]{"  ", "가".repeat(1001)}) {
            assertThat(write(one, bad)).isEqualTo("/new");
        }
    }

    @Test
    void 형식에_안_맞는_명세는_들어가지_않고_글자는_그대로_보여_준다() throws Exception {
        long before = db.sql("SELECT count(*) FROM strategies").query(Long.class).single();
        mvc.perform(post("/strategies").with(csrf()).session(member("MEMBER")).param("spec", "{\"name\":\"</textarea><script>\"}"))
                .andExpect(status().isOk()).andExpect(content().string(not(containsString("<script>"))));
        assertThat(db.sql("SELECT count(*) FROM strategies").query(Long.class).single()).isEqualTo(before);
    }

    @Test
    void 기록장은_아무도_고치거나_지울_수_없다() throws Exception {
        String hash = UUID.randomUUID().toString();
        JdbcClient worker = as("arbiter_worker");
        worker.sql("""
                INSERT INTO verdict_ledger (rule_hash, family, verdict, draft, report, result)
                VALUES (?, 'momentum', 'reject', true, '{"spec":{"name":"기록장 시험"}}', '{}')""").param(hash).update();
        for (String role : new String[]{"arbiter_worker", "arbiter_web", "arbiter_owner"}) {
            for (String sql : new String[]{"UPDATE verdict_ledger SET verdict = 'pass'", "DELETE FROM verdict_ledger",
                    "UPDATE trial_ledger SET family = 'x'", "DELETE FROM trial_ledger", "TRUNCATE verdict_ledger"}) {
                assertThatThrownBy(() -> as(role).sql(sql).update()).as(role + ": " + sql).isInstanceOf(RuntimeException.class);
            }
        }
        assertThatThrownBy(() -> db.sql("""
                INSERT INTO verdict_ledger (rule_hash, family, verdict, draft, report, result)
                VALUES ('x', 'x', 'pass', false, '{}', '{}')""").update()).isInstanceOf(RuntimeException.class);
        mvc.perform(get("/ledger").session(member("MEMBER"))).andExpect(content().string(containsString("완료된 검증")))
                .andExpect(content().string(not(containsString("기록장 시험"))))  // 남에게는 횟수만 보인다
                .andExpect(content().string(not(containsString("momentum"))));
    }

    /** 끝난 검증을 하나 만들고 번호를 돌려준다. 화면 글자는 worker의 시험이 만든 예시다. */
    private long finished(MockHttpSession owner, String page) throws Exception {
        mvc.perform(post("/strategies").with(csrf()).session(owner).param("spec", example("momentum")));
        JdbcClient worker = as("arbiter_worker");
        long job = worker.sql("SELECT max(id) FROM verify_queue").query(Long.class).single();
        worker.sql("UPDATE verify_queue SET status = 'done' WHERE id = ?").param(job).update();
        worker.sql("""
                INSERT INTO verdict_ledger (queue_id, strategy_id, rule_hash, family, verdict, draft, report, result, page)
                SELECT id, strategy_id, 'x', 'momentum', 'hold', true, '{}', '{}', ?::jsonb FROM verify_queue WHERE id = ?""")
                .params(page, job).update();
        return job;
    }

    private String page() throws Exception {
        return new ClassPathResource("examples/report-page.fake.json").getContentAsString(StandardCharsets.UTF_8);
    }

    @Test
    void 보고서는_작업_서버가_만든_글을_화면에_쓰는_말로_보여_준다() throws Exception {
        MockHttpSession one = member("MEMBER");
        String body = mvc.perform(get("/verifications/" + finished(one, page())).session(one)).andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString(StandardCharsets.UTF_8);
        JsonNode page = JsonMapper.shared().readTree(page());
        List<String> words = new ArrayList<>(List.of(page.path("headline").asString()));
        for (String table : List.of("metrics", "years")) {
            page.path(table).forEach(row -> row.forEach(v -> words.add(v.asString())));
        }
        for (String rows : List.of("gates", "rebuttals", "checks")) {
            page.path(rows).forEach(row -> words.addAll(List.of(row.path("mark").asString(), row.path("title").asString(),
                    row.path("text").asString())));
        }
        for (String list : List.of("reasons", "flip_conditions", "rule")) {
            page.path(list).forEach(v -> words.addAll(List.of(wording.say(v.asString()).split(list.equals("rule") ? ": " : "\n", 2))));
        }
        String shown = HtmlUtils.htmlUnescape(body);
        assertThat(words).hasSizeGreaterThan(50).allSatisfy(w -> assertThat(shown).contains(wording.say(w)));
        assertThat(shown).contains(page.path("original_text").asString())
                .doesNotContain("알아 둘 점", "관문", "봉인 구간", "synthetic", "현금 배당");
        assertThat(body).contains("data-equity=").doesNotContain("style=");  // 보안 정책이 인라인 스타일을 막는다
    }

    @Test
    void 남의_검증은_주소를_직접_넣어도_없는_것과_같다() throws Exception {
        long job = finished(member("MEMBER"), page());
        for (String role : new String[]{"MEMBER", "TEAM"}) {
            mvc.perform(get("/verifications/" + job).session(member(role))).andExpect(status().isNotFound());
        }
        mvc.perform(get("/verifications/999999999").session(member("MEMBER"))).andExpect(status().isNotFound());
        mvc.perform(get("/verifications/" + job)).andExpect(redirectedUrl("/login"));
        assertThat(db.sql("SELECT count(*) FROM report_seen WHERE queue_id = ?").param(job).query(Long.class).single()).isZero();
    }

    @Test
    void 끝난_검증은_열어_볼_때까지_새_결과로_알린다() throws Exception {
        MockHttpSession one = member("MEMBER");
        long job = finished(one, page());
        mvc.perform(get("/").session(one)).andExpect(content().string(containsString("새 결과 1")));
        mvc.perform(get("/verifications/" + job).session(one)).andExpect(content().string(not(containsString("새 결과"))));
        mvc.perform(get("/").session(one)).andExpect(content().string(not(containsString("새 결과 1"))));
    }

    @Test
    void 도는_검증에는_하는_일과_남은_시간이_보인다() throws Exception {
        MockHttpSession one = member("MEMBER");
        mvc.perform(post("/strategies").with(csrf()).session(one).param("spec", example("momentum")));
        JdbcClient worker = as("arbiter_worker");
        long job = worker.sql("SELECT max(id) FROM verify_queue").query(Long.class).single();
        mvc.perform(get("/verifications/" + job).session(one)).andExpect(content().string(containsString("예상 소요 시간은 약")));
        worker.sql("UPDATE verify_queue SET status = 'running', stage = '보고서 작성 중', started_at = now() WHERE id = ?")
                .param(job).update();
        mvc.perform(get("/verifications/" + job).session(one)).andExpect(content().string(containsString("보고서 작성 중")))
                .andExpect(content().string(containsString("분 남았습니다")));
        worker.sql("UPDATE verify_queue SET status = 'failed', error = 'OSError: D:/secret' WHERE id = ?").param(job).update();
        mvc.perform(get("/verifications/" + job).session(one)).andExpect(content().string(containsString("검증 서버에 오류가 발생해")))
                .andExpect(content().string(not(containsString("secret"))));
    }

    private JsonNode fake(String name) throws Exception {
        return JsonMapper.builder().build().readTree(
                new ClassPathResource("examples/" + name + ".fake.json").getContentAsString(StandardCharsets.UTF_8));
    }

    /** ARBITER가 낸 전략을 작업 서버처럼 더하고, 판결과 추적 자료를 적는다. */
    private long tracked() throws Exception {
        JdbcClient worker = as("arbiter_worker");
        String hash = UUID.randomUUID().toString().substring(0, 16);
        long id = worker.sql("SELECT add_system_strategy('시험 전략', 'momentum', ?::jsonb, ?)").params(example("momentum"), hash)
                .query(Long.class).single();
        assertThat(worker.sql("SELECT add_system_strategy('시험 전략', 'momentum', ?::jsonb, ?)").params(example("momentum"), hash)
                .query(Long.class).single()).isEqualTo(id);  // 같은 규칙은 한 번만 더한다
        worker.sql("""
                INSERT INTO verdict_ledger (strategy_id, rule_hash, family, verdict, draft, report, result, page)
                VALUES (?, ?, 'momentum', 'reject', true, '{}', '{}', ?::jsonb)""").params(id, hash, fake("report-page").toString()).update();
        worker.sql("INSERT INTO track_pages (strategy_id, kind, as_of, page) VALUES (?, 'replay', '2025-12-30', ?::jsonb)")
                .params(id, fake("track-page").toString()).update();
        return id;
    }

    @Test
    void 포트폴리오_화면은_작업_서버의_글자를_그대로_보여_준다() throws Exception {
        JsonNode page = fake("portfolio-page");
        as("arbiter_worker").sql("""
                INSERT INTO portfolio_pages (kind, as_of, page) VALUES ('live', '2999-12-31', ?::jsonb)
                ON CONFLICT (kind, as_of) DO UPDATE SET page = excluded.page""").param(page.toString()).update();
        MockHttpSession one = member("MEMBER");
        String html = "";
        for (String path : List.of("/portfolio", "/portfolio/analysis")) {
            html += HtmlUtils.htmlUnescape(mvc.perform(get(path).session(one)).andExpect(status().isOk())
                    .andReturn().getResponse().getContentAsString());
        }
        for (String key : List.of("metrics", "years", "months", "parts", "correlations")) {
            for (JsonNode row : page.path(key)) {
                for (JsonNode cell : row) {
                    assertThat(html).contains(cell.asString().split(" \\(|\\)$"));  // 괄호 안의 말은 따로 적힌다
                }
            }
        }
        assertThat(html).contains(page.path("note").asString(), page.path("holdings").get(0).path("text").asString(),
                page.path("tracked").get(0).path("text").asString(), "data-names=");
    }

    @Test
    void 시장_화면은_작업_서버의_글자를_그대로_보여_주고_수급은_끌_수_있다() throws Exception {
        JsonNode page = fake("market-page");
        JsonNode flows = fake("market-flows");
        String add = """
                INSERT INTO market_pages (as_of, page, flows) VALUES ('2999-12-31', ?::jsonb, ?::jsonb)
                ON CONFLICT (as_of) DO UPDATE SET page = excluded.page, flows = excluded.flows""";
        as("arbiter_worker").sql(add).params(page.toString(), flows.toString()).update();
        MockHttpSession one = member("MEMBER");
        String html = market(one);
        for (String key : List.of("changes", "state_reasons", "indexes", "breadth", "etfs")) {
            for (JsonNode row : page.path(key)) {
                for (JsonNode cell : row.isArray() ? row : List.of(row)) {
                    assertThat(html).contains(cell.asString().matches("E\\d+") ? "" : cell.asString());  // 종목코드는 보이지 않는다
                }
            }
        }
        for (JsonNode table : page.path("sectors")) {
            for (JsonNode row : table.path("rows")) {
                assertThat(html).contains(row.get(0).asString(), row.get(4).asString(),
                        flows.path("sectors").path(table.path("market").asString()).path(row.get(0).asString()).get(3).asString());
            }
        }
        for (JsonNode row : flows.path("etf_ranks")) {
            assertThat(html).contains(row.path("text").asString(), row.path("mark").asString());
        }
        assertThat(html).contains(page.path("state").asString(), page.path("mood_method").asString(), flows.path("trend_note").asString(),
                page.path("strategies").get(0).path("name").asString(), "data-range=\"[0,100]\"");

        for (JsonNode x : page.path("abroad").get(0).path("before")) {
            assertThat(html).contains(x.get(0).asString(), x.get(1).asString());
        }
        String tile = page.path("heat").get(0).path("sectors").iterator().next().get(0).get(0).asString();
        assertThat(html).contains("data-heat=", tile, "히트맵", "data-load=\"/market/vix\"");

        var hidden = new MarketController(db, pages, new Vix(""), false);  // 밖에 공개하는 서버에서는 수급을 읽지도 않는다
        var model = new ExtendedModelMap();
        assertThat(hidden.market(model)).isEqualTo("market");
        assertThat(model).containsKey("page").doesNotContainKey("flows").containsEntry("vix", false);
        as("arbiter_worker").sql(add).params(page.toString(), null).update();
        assertThat(market(one)).contains(page.path("state").asString()).doesNotContain("외국인", "순매수", "수급 흐름");
        var old = (ObjectNode) page;  // 히트맵이 생기기 전에 저장한 화면도 열린다
        old.remove(List.of("heat", "abroad"));
        as("arbiter_worker").sql(add).params(old.toString(), null).update();
        assertThat(market(one)).contains("업종별 수익률").doesNotContain("data-heat", "금융 스트레스 지수");
    }

    @Test
    void VIX는_마지막_종가를_보이고_받지_못하면_화면을_막지_않는다() throws Exception {
        var body = new StringBuilder("DATE,OPEN,HIGH,LOW,CLOSE\n");
        for (int i = 0; i < 300; i++) {
            body.append("%s,9,9,9,%d.5\n".formatted(LocalDate.of(2026, 1, 1).plusDays(i).format(DateTimeFormatter.ofPattern("MM/dd/yyyy")), 10 + i % 7));
        }
        var answer = new AtomicReference<>(body.toString());
        HttpServer far = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        far.createContext("/", x -> {
            byte[] bytes = answer.get().getBytes(StandardCharsets.UTF_8);
            x.sendResponseHeaders(200, bytes.length);
            x.getResponseBody().write(bytes);
            x.close();
        });
        far.start();
        try {
            var vix = new Vix("http://127.0.0.1:" + far.getAddress().getPort() + "/vix.csv");
            assertThat(vix.gauge()).containsEntry("as_of", "2026-10-27").containsEntry("value", "15.50").containsEntry("change", "+1.00")
                    .containsEntry("before", List.of(List.of("1주 전", "10.50"), List.of("1개월 전", "16.50"), List.of("1년 전", "15.50")));
            assertThat((List<?>) vix.gauge().get("line")).hasSize(253);
            answer.set("<html>점검 중</html>");
            assertThat(vix.gauge()).isEmpty();
            assertThat(new Vix(" ").gauge()).isEmpty();
        } finally {
            far.stop(0);
        }
    }

    @Test
    void 텔레그램은_일회용_코드로_잇고_대화방_번호는_웹이_읽을_수_없다() throws Exception {
        JdbcClient worker = as("arbiter_worker");
        worker.sql("INSERT INTO telegram_bot (username) VALUES ('test_bot') ON CONFLICT (one) DO UPDATE SET username = excluded.username").update();
        MockHttpSession one = member("MEMBER");
        mvc.perform(get("/telegram").session(one)).andExpect(content().string(containsString("연결하기"))).andExpect(content().string(not(containsString("t.me"))));
        mvc.perform(post("/telegram/code").session(one)).andExpect(status().isForbidden());  // CSRF 표가 없으면 거절
        mvc.perform(post("/telegram/code").with(csrf()).session(one)).andExpect(redirectedUrl("/telegram"));
        String html = mvc.perform(get("/telegram").session(one)).andReturn().getResponse().getContentAsString();
        var link = Pattern.compile("https://t\\.me/test_bot\\?start=([A-Za-z0-9_-]{24})\"").matcher(html);
        assertThat(link.find()).isTrue();
        assertThat(html).contains("refresh.js");
        String hash = Invites.hash(link.group(1));
        assertThat(db.sql("SELECT count(*) FROM telegram_links WHERE code_hash = ?").param(link.group(1)).query(Long.class).single()).isZero();
        assertThat(db.sql("SELECT count(*) FROM telegram_links WHERE code_hash = ?").param(hash).query(Long.class).single()).isOne();
        mvc.perform(get("/telegram").session(member("MEMBER"))).andExpect(content().string(not(containsString("t.me"))));

        assertThat(worker.sql("UPDATE telegram_links SET chat_id = 7, linked_at = now(), code_hash = NULL WHERE code_hash = ?").param(hash).update()).isOne();
        mvc.perform(get("/telegram").session(one)).andExpect(content().string(containsString("연결됨"))).andExpect(content().string(not(containsString("t.me"))));
        mvc.perform(post("/telegram").with(csrf()).session(one).param("market", "daily")).andExpect(redirectedUrl("/telegram?saved"));
        mvc.perform(post("/telegram").with(csrf()).session(one).param("market", "buy").param("verdicts", "true"));  // 없는 종류는 저장하지 않는다
        assertThat(worker.sql("SELECT market || verdicts FROM telegram_links WHERE chat_id = 7").query(String.class).single()).isEqualTo("dailyfalse");
        assertThatThrownBy(() -> db.sql("SELECT chat_id FROM telegram_links").query(Long.class).list()).hasMessageContaining("permission denied");
        mvc.perform(post("/telegram/off").with(csrf()).session(one)).andExpect(redirectedUrl("/telegram?off"));
        assertThat(worker.sql("SELECT count(*) FROM telegram_links WHERE chat_id = 7").query(Long.class).single()).isZero();
    }

    private String market(MockHttpSession who) throws Exception {
        return HtmlUtils.htmlUnescape(mvc.perform(get("/market").session(who)).andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString());
    }

    @Test
    void ARBITER의_전략은_누구나_따라가고_회원의_전략은_남에게_안_보인다() throws Exception {
        long id = tracked();
        MockHttpSession one = member("MEMBER");
        mvc.perform(get("/strategies/" + id).session(one)).andExpect(content().string(containsString(fake("track-page").path("holdings").get(0).path("name").asString())));
        mvc.perform(get("/strategies/" + id + "/report").session(one)).andExpect(content().string(containsString("팔로우")));
        for (int i = 0; i < 2; i++) {
            mvc.perform(post("/strategies/" + id + "/follow").with(csrf()).session(one).param("on", "true"))
                    .andExpect(redirectedUrl("/strategies/" + id + "/report"));
        }
        mvc.perform(get("/").session(one)).andExpect(content().string(containsString("팔로우한 전략")));
        mvc.perform(post("/strategies/" + id + "/follow").with(csrf()).session(one).param("on", "false"));
        mvc.perform(get("/").session(one)).andExpect(content().string(not(containsString("팔로우한 전략"))));
        mvc.perform(post("/strategies/" + id + "/joins").with(csrf()).session(one).param("on", "true")).andExpect(status().isNotFound());

        mvc.perform(post("/strategies").with(csrf()).session(one).param("spec", example("lowvol")));
        long mine = db.sql("SELECT max(id) FROM strategies").query(Long.class).single();
        mvc.perform(get("/strategies/" + mine).session(one)).andExpect(status().isOk())
                .andExpect(content().string(containsString("아직 추적 데이터가 없습니다")));
        MockHttpSession other = member("MEMBER");
        for (String path : List.of("/strategies/" + mine, "/strategies/" + mine + "/report", "/strategies/999999999")) {
            mvc.perform(get(path).session(other)).andExpect(status().isNotFound());
        }
        mvc.perform(get("/strategies/" + mine + "/report").session(one)).andExpect(status().isNotFound());
        mvc.perform(post("/strategies/" + mine + "/follow").with(csrf()).session(other).param("on", "true")).andExpect(status().isNotFound());
        mvc.perform(post("/strategies/" + mine + "/joins").with(csrf()).session(other).param("on", "true")).andExpect(status().isNotFound());
        assertThat(db.sql("SELECT joins FROM strategies WHERE id = ?").param(mine).query(Boolean.class).single()).isFalse();
        mvc.perform(post("/strategies/" + mine + "/joins").with(csrf()).session(one).param("on", "true"));
        assertThat(db.sql("SELECT joins FROM strategies WHERE id = ?").param(mine).query(Boolean.class).single()).isTrue();
    }

    @Test
    void 전략_목록에는_ARBITER가_낸_전략만_관문의_초과_성과와_함께_보인다() throws Exception {
        long id = tracked();
        MockHttpSession one = member("MEMBER");
        finished(one, page());
        long mine = db.sql("SELECT max(id) FROM strategies").query(Long.class).single();
        String html = mvc.perform(get("/strategies").session(one)).andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString(StandardCharsets.UTF_8);
        String row = html.substring(html.indexOf("/strategies/" + id + "/report"));
        String gate = "";
        for (JsonNode g : fake("report-page").path("gates")) {
            gate = g.path("title").asString().equals("비용을 뺀 성과") ? g.path("text").asString() : gate;
        }
        String excess = gate.replaceFirst(".*기본 비용 ([+-][0-9.]+%).*", "$1");
        assertThat(excess).matches("[+-][0-9.]+%");
        assertThat(row.substring(0, row.indexOf("</a>"))).contains("기각", excess, "2025년 시뮬레이션",
                fake("track-page").path("metrics").get(0).get(1).asString());
        assertThat(html).doesNotContain("/strategies/" + mine);
    }

    @Test
    void 고쳐서_다시_낼_때는_내가_적은_글만_채워_준다() throws Exception {
        MockHttpSession one = member("MEMBER");
        mvc.perform(post("/strategies").with(csrf()).session(one).param("spec", example("lowvol")));
        long mine = db.sql("SELECT max(id) FROM strategies").query(Long.class).single();
        String text = JsonMapper.shared().readTree(example("lowvol")).path("original_text").asString();
        mvc.perform(get("/new?from=" + mine).session(one)).andExpect(content().string(containsString(">" + text + "</textarea>")));
        mvc.perform(get("/new?from=" + mine).session(member("TEAM"))).andExpect(status().isNotFound());
    }

    @Test
    void ARBITER_계정으로는_로그인할_수_없다() throws Exception {
        for (String word : List.of("!", "test-password-1")) {
            mvc.perform(post("/login").with(csrf()).param("email", "system@arbiter.invalid").param("password", word))
                    .andExpect(redirectedUrl("/login?error"));
        }
    }
}
