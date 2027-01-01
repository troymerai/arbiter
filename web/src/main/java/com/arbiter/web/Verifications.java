package com.arbiter.web;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

/** 검증의 진행 상태와 결과를 읽는다. 언제나 낸 사람의 번호로 걸러서 남의 것은 없는 것과 같다. */
@Component
class Verifications {

    /** 작업 서버(jobs/worker.py)가 적는 단계의 글자. 진행 화면에 이 순서로 보인다. */
    static final List<String> STAGES = List.of("검증 항목 선정 중", "백테스트 전 약점 검토 중", "백테스트 실행 중",
            "백테스트 결과 검토 중", "추가 검사 실행 중", "보고서 작성 중");

    /** 같은 단계를 회원에게 보일 말로 적은 것. 순서가 위와 같다. */
    static final List<List<String>> STEPS = List.of(List.of("검사할 것 정하기", "AI가 이 전략에 맞는 검사를 골라요."),
            List.of("약점 먼저 찾기", "결과를 보기 전에 약해 보이는 곳을 적어요."), List.of("과거 기록으로 계산하기", "4년 동안 샀다면 어땠을지 계산해요."),
            List.of("결과 따져 보기", "AI가 결과를 보고 다시 반박해요."), List.of("추가로 검사하기", "반박이 맞는지 숫자로 확인해요."),
            List.of("보고서 쓰기", "통과, 보류, 기각 중 하나로 정해요."));

    /** ahead: 앞에 남은 검증 수. minutes: 끝날 때까지 남은 어림 시간. since, gain, usual: 판결 뒤에 굴려 본 자료. */
    record Row(long id, long strategy, String name, String text, int version, String status, String stage, String verdict,
               boolean draft, LocalDateTime createdAt, String error, boolean seen, long ahead, long minutes, String excess,
               String since, String gain, String usual) {

        public boolean moving() {
            return status.equals("queued") || status.equals("running");
        }

        /** 지금 하는 단계의 순서. 아직 시작하지 않았으면 -1이다. 막 시작해서 단계가 적히기 전에는 첫 단계로 본다. */
        public int step() {
            return !status.equals("running") ? -1 : stage == null ? 0 : STAGES.indexOf(stage);
        }

        /** 회원에게 보일 멈춘 이유. 작업 PC 안의 오류 내용은 보이지 않는다. */
        public String reason() {
            if (!status.equals("failed")) {
                return null;
            }
            return error != null && error.startsWith("명세가 맞지 않습니다") ? "전략 규칙에 맞지 않는 값이 있어서 검증하지 못했어요."
                    : "검증하는 컴퓨터에 문제가 생겨서 멈췄어요. 운영자에게 알렸어요.";
        }
    }

    record News(long id, String name, String status, String verdict, LocalDate day) {
    }

    record Totals(long rules, long runs, long pass, long hold, long reject) {
    }

    private static final String ROWS = """
            WITH usual AS (  -- 최근 20건이 실제로 걸린 시간. 아직 없으면 4분으로 본다
                SELECT coalesce(avg(extract(epoch FROM finished_at - started_at)), 240) AS seconds
                FROM (SELECT * FROM verify_queue WHERE status = 'done' AND started_at IS NOT NULL
                      ORDER BY id DESC LIMIT 20) x)
            SELECT q.id, s.id AS strategy, s.name, s.spec ->> 'original_text' AS text, s.version, q.status, q.stage, l.verdict, coalesce(l.draft, false) AS draft,
                   q.created_at AT TIME ZONE 'Asia/Seoul' AS created_at, q.error, seen.queue_id IS NOT NULL AS seen,
                   a.ahead, ceil(CASE q.status
                       WHEN 'running' THEN greatest(usual.seconds - extract(epoch FROM now() - q.started_at), 30)
                       ELSE usual.seconds * (a.ahead + 1) END / 60)::bigint AS minutes,
            """ + Strategies.EXCESS + """
             AS excess, t.since, t.gain, t.usual
            FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id CROSS JOIN usual
            CROSS JOIN LATERAL (SELECT count(*) AS ahead FROM verify_queue w
                                WHERE w.id < q.id AND w.status IN ('queued', 'running')) a
            LEFT JOIN report_seen seen ON seen.queue_id = q.id
            LEFT JOIN LATERAL (SELECT verdict, draft, page FROM verdict_ledger v WHERE v.queue_id = q.id
                               ORDER BY v.id DESC LIMIT 1) l ON true  -- 초안 뒤에 확정 판정이 더해질 수 있다
            """ + Strategies.TRACK + """
            WHERE s.owner_id = ?""";

    private final JdbcClient db;

    Verifications(JdbcClient db) {
        this.db = db;
    }

    List<Row> of(long owner) {
        return db.sql(ROWS + " ORDER BY q.id DESC LIMIT 100").param(owner).query(Row.class).list();
    }

    Optional<Row> one(long owner, long id) {
        return db.sql(ROWS + " AND q.id = ?").params(owner, id).query(Row.class).optional();
    }

    long waiting(long owner) {
        return db.sql("""
                SELECT count(*) FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id
                WHERE s.owner_id = ? AND q.status IN ('queued', 'running')""").param(owner).query(Long.class).single();
    }

    /** 끝났는데 아직 열어 보지 않은 검증의 수. */
    long unseen(String email) {
        return db.sql("""
                SELECT count(*) FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id
                JOIN members m ON m.id = s.owner_id
                WHERE m.email = ? AND q.status IN ('done', 'failed')
                  AND NOT EXISTS (SELECT 1 FROM report_seen r WHERE r.queue_id = q.id)""")
                .param(email).query(Long.class).single();
    }

    /** 알림에 보이는 내 검증의 최근 결과. */
    List<News> news(String email) {
        return db.sql("""
                SELECT q.id, s.name, q.status, l.verdict, (q.finished_at AT TIME ZONE 'Asia/Seoul')::date AS day
                FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id JOIN members m ON m.id = s.owner_id
                LEFT JOIN LATERAL (SELECT verdict FROM verdict_ledger v WHERE v.queue_id = q.id ORDER BY v.id DESC LIMIT 1) l ON true
                WHERE m.email = ? AND q.status IN ('done', 'failed') ORDER BY q.id DESC LIMIT 6""")
                .param(email).query(News.class).list();
    }

    void markSeen(long id) {
        db.sql("INSERT INTO report_seen (queue_id) VALUES (?) ON CONFLICT DO NOTHING").param(id).update();
    }

    /** 마지막 판정의 화면 글자. contracts의 report-page 모양이다. */
    Optional<String> page(long id) {
        return db.sql("SELECT page::text FROM verdict_ledger WHERE queue_id = ? AND page IS NOT NULL ORDER BY id DESC LIMIT 1")
                .param(id).query(String.class).optional();
    }

    /** 모두에게 보이는 것은 횟수뿐이다. 이름, 계열, 규칙은 낸 사람만 본다. */
    Totals totals() {
        return db.sql("""
                SELECT (SELECT count(DISTINCT rule_hash) FROM trial_ledger) AS rules, count(*) AS runs,
                       count(*) FILTER (WHERE verdict = 'pass') AS pass, count(*) FILTER (WHERE verdict = 'hold') AS hold,
                       count(*) FILTER (WHERE verdict = 'reject') AS reject
                FROM (SELECT DISTINCT ON (coalesce(queue_id, -id)) verdict FROM verdict_ledger WHERE reused_from IS NULL
                      ORDER BY coalesce(queue_id, -id), id DESC) last""").query(Totals.class).single();
    }
}
