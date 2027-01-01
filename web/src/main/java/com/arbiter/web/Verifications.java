package com.arbiter.web;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

/** 검증의 진행 상태와 결과를 읽는다. 언제나 낸 사람의 번호로 걸러서 남의 것은 없는 것과 같다. */
@Component
class Verifications {

    /** ahead: 앞에 남은 검증 수. minutes: 끝날 때까지 남은 어림 시간. */
    record Row(long id, String name, int version, String status, String stage, String verdict, boolean draft,
               LocalDateTime createdAt, String error, boolean seen, long ahead, long minutes) {

        public boolean moving() {
            return status.equals("queued") || status.equals("running");
        }

        /** 회원에게 보일 멈춘 이유. 작업 PC 안의 오류 내용은 보이지 않는다. */
        public String reason() {
            if (!status.equals("failed")) {
                return null;
            }
            return error != null && error.startsWith("명세가 맞지 않습니다") ? error
                    : "작업 PC에서 문제가 생겨 멈췄습니다. 운영자에게 알림이 갔습니다.";
        }
    }

    record Totals(long rules, long runs, long pass, long hold, long reject) {
    }

    private static final String ROWS = """
            WITH usual AS (  -- 최근 20건이 실제로 걸린 시간. 아직 없으면 4분으로 본다
                SELECT coalesce(avg(extract(epoch FROM finished_at - started_at)), 240) AS seconds
                FROM (SELECT * FROM verify_queue WHERE status = 'done' AND started_at IS NOT NULL
                      ORDER BY id DESC LIMIT 20) x)
            SELECT q.id, s.name, s.version, q.status, q.stage, l.verdict, coalesce(l.draft, false) AS draft,
                   q.created_at AT TIME ZONE 'Asia/Seoul' AS created_at, q.error, seen.queue_id IS NOT NULL AS seen,
                   a.ahead, ceil(CASE q.status
                       WHEN 'running' THEN greatest(usual.seconds - extract(epoch FROM now() - q.started_at), 30)
                       ELSE usual.seconds * (a.ahead + 1) END / 60)::bigint AS minutes
            FROM verify_queue q JOIN strategies s ON s.id = q.strategy_id CROSS JOIN usual
            CROSS JOIN LATERAL (SELECT count(*) AS ahead FROM verify_queue w
                                WHERE w.id < q.id AND w.status IN ('queued', 'running')) a
            LEFT JOIN report_seen seen ON seen.queue_id = q.id
            LEFT JOIN LATERAL (SELECT verdict, draft FROM verdict_ledger v WHERE v.queue_id = q.id
                               ORDER BY v.id DESC LIMIT 1) l ON true  -- 초안 뒤에 확정 판정이 더해질 수 있다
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

    void markSeen(long id) {
        db.sql("INSERT INTO report_seen (queue_id) VALUES (?) ON CONFLICT DO NOTHING").param(id).update();
    }

    /** 마지막 판정의 화면 글자. contracts의 report-page 모양이다. */
    Optional<String> page(long id) {
        return db.sql("SELECT page::text FROM verdict_ledger WHERE queue_id = ? AND page IS NOT NULL ORDER BY id DESC LIMIT 1")
                .param(id).query(String.class).optional();
    }

    /** 판결 뒤에도 굴려 본 자료가 있으면 그 전략의 번호. */
    Optional<Long> tracked(long id) {
        return db.sql("""
                SELECT q.strategy_id FROM verify_queue q
                WHERE q.id = ? AND EXISTS (SELECT 1 FROM track_pages t WHERE t.strategy_id = q.strategy_id)""")
                .param(id).query(Long.class).optional();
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
