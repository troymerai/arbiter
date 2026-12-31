package com.arbiter.web;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.servlet.MockMvc;

import java.nio.charset.StandardCharsets;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.not;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.csrf;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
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
                .andExpect(redirectedUrl("/")).andReturn().getRequest().getSession();
    }

    private MockHttpSession member(String role) throws Exception {
        String mail = mail();
        join(invites.create(role, null), mail, null);
        return login(mail);
    }

    private String example(String name) throws Exception {
        return new ClassPathResource("examples/strategy-spec." + name + ".json").getContentAsString(StandardCharsets.UTF_8);
    }

    private JdbcClient as(String role) {
        return JdbcClient.create(new DriverManagerDataSource(url, role, password));
    }

    @Test
    void 로그인하지_않으면_로그인_화면으로_보낸다() throws Exception {
        for (String path : new String[]{"/", "/ledger", "/invites"}) {
            mvc.perform(get(path)).andExpect(redirectedUrl("/login"));
        }
        mvc.perform(get("/login")).andExpect(status().isOk()).andExpect(content().string(containsString("초대 코드로 가입하기")));
    }

    @Test
    void 초대_코드는_한_번만_쓸_수_있다() throws Exception {
        join("없는-코드", mail(), "초대 코드가 맞지 않거나");
        String code = invites.create("MEMBER", null);
        join(code, mail(), null);
        join(code, mail(), "초대 코드가 맞지 않거나");
        assertThat(db.sql("SELECT count(*) FROM invites WHERE code_hash = ?").param(code).query(Long.class).single()).isZero();
        String old = invites.create("MEMBER", null);
        as("arbiter_owner").sql("UPDATE invites SET expires_at = now() - interval '1 minute' WHERE code_hash = ?")
                .param(Invites.hash(old)).update();
        join(old, mail(), "초대 코드가 맞지 않거나");
    }

    @Test
    void 팀원만_초대할_수_있다() throws Exception {
        mvc.perform(post("/invites").with(csrf()).session(member("MEMBER"))).andExpect(status().isForbidden());
        MockHttpSession team = member("TEAM");
        mvc.perform(post("/invites").with(csrf()).session(team)).andExpect(content().string(containsString("새 코드")));
        mvc.perform(post("/invites").session(team)).andExpect(status().isForbidden());  // CSRF 표가 없으면 거절
    }

    @Test
    void 낸_전략은_대기열에_들어가고_남에게는_안_보인다() throws Exception {
        MockHttpSession one = member("MEMBER");
        for (String name : new String[]{"momentum", "lowvol", "high250"}) {
            mvc.perform(post("/strategies").with(csrf()).session(one).param("spec", example(name))).andExpect(redirectedUrl("/?sent"));
        }
        mvc.perform(get("/").session(one)).andExpect(content().string(containsString("12-1 모멘텀")))
                .andExpect(content().string(containsString("기다리는 중")));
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
        mvc.perform(get("/").session(one)).andExpect(content().string(containsString("판단 보류")))
                .andExpect(content().string(containsString("초안")));
        worker.sql(add).params("reject", false, job).update();
        mvc.perform(get("/").session(one)).andExpect(content().string(containsString("기각")))
                .andExpect(content().string(not(containsString("판단 보류")))).andExpect(content().string(not(containsString("초안"))));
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
        mvc.perform(get("/ledger").session(member("MEMBER"))).andExpect(content().string(containsString("기록장 시험")));
    }
}
