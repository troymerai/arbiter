package com.arbiter.web;

import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;

import java.time.LocalDate;
import java.util.List;
import java.util.Optional;

/** 전략을 읽는다. 회원이 볼 수 있는 것은 ARBITER가 낸 전략(shared)과 자기가 낸 전략뿐이고, 나머지는 없는 것과 같다. */
@Component
class Strategies {

    /** job: 내가 낸 전략이면 그 검증의 번호. */
    record Strategy(long id, String name, int version, String text, boolean shared, boolean mine, boolean joins, String verdict,
                    boolean draft, boolean followed, Long job) {
    }

    /** ARBITER가 낸 전략 하나. gain과 usual은 추적한 기간의 수익률과 같은 종목군의 평균이다. */
    record Listed(long id, String name, String text, String verdict, boolean draft, LocalDate first, String excess, String since,
                  String gain, String usual, boolean followed) {

        /** 목록을 거를 때 쓰는 이름. */
        public String kinds() {
            return followed ? verdict + " followed" : verdict;
        }
    }

    record Judgement(LocalDate day, String verdict, boolean draft, String excess) {
    }

    /** 관문에 적힌 연 초과 성과를 글자 그대로 꺼낸다. 웹은 숫자를 다시 계산하지 않는다. l은 verdict_ledger의 줄이다. */
    static final String EXCESS = """
            (SELECT substring(g ->> 'text' FROM '기본 비용 ([+-][0-9.]+%)') FROM jsonb_array_elements(l.page -> 'gates') g
             WHERE g ->> 'title' = '비용을 뺀 성과')""";

    /** 가장 새로운 추적 자료. 실제 추적이 있으면 연습보다 먼저다. s는 strategies의 줄이다. */
    static final String TRACK = """
            LEFT JOIN LATERAL (
                SELECT page #>> '{metrics,0,1}' AS gain, page #>> '{metrics,0,2}' AS usual,
                       CASE kind WHEN 'live' THEN '판결 이후' ELSE extract(year FROM as_of) || '년 시뮬레이션' END AS since
                FROM track_pages p WHERE p.strategy_id = s.id ORDER BY kind = 'live' DESC, as_of DESC LIMIT 1) t ON true
            """;

    private final JdbcClient db;

    Strategies(JdbcClient db) {
        this.db = db;
    }

    Strategy find(long member, long id) {
        return db.sql("""
                SELECT s.id, s.name, s.version, s.spec ->> 'original_text' AS text, s.shared, s.owner_id = ? AS mine, s.joins,
                       l.verdict, coalesce(l.draft, false) AS draft, f.member_id IS NOT NULL AS followed,
                       (SELECT max(q.id) FROM verify_queue q WHERE q.strategy_id = s.id) AS job
                FROM strategies s
                LEFT JOIN follows f ON f.strategy_id = s.id AND f.member_id = ?
                LEFT JOIN LATERAL (SELECT verdict, draft FROM verdict_ledger v WHERE v.strategy_id = s.id
                                   ORDER BY v.id DESC LIMIT 1) l ON true
                WHERE s.id = ? AND (s.shared OR s.owner_id = ?)""").params(member, member, id, member)
                .query(Strategy.class).optional().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }

    /** 판결이 나온 ARBITER의 전략. 새 판결이 먼저, 같은 날이면 초과 성과가 큰 것이 먼저다. */
    List<Listed> shared(long member) {
        return db.sql("""
                SELECT * FROM (
                    SELECT s.id, s.name, s.spec ->> 'original_text' AS text, l.verdict, l.draft,
                           (SELECT min(v.created_at AT TIME ZONE 'Asia/Seoul')::date FROM verdict_ledger v
                            WHERE v.strategy_id = s.id) AS first,
                    """ + EXCESS + """
                     AS excess, t.since, t.gain, t.usual, f.member_id IS NOT NULL AS followed
                    FROM strategies s
                    JOIN LATERAL (SELECT verdict, draft, page FROM verdict_ledger v WHERE v.strategy_id = s.id
                                  ORDER BY v.id DESC LIMIT 1) l ON true
                    """ + TRACK + """
                    LEFT JOIN follows f ON f.strategy_id = s.id AND f.member_id = ?
                    WHERE s.shared) x
                ORDER BY first DESC, nullif(trim(BOTH '+%' FROM excess), '')::numeric DESC NULLS LAST, id""")
                .param(member).query(Listed.class).list();
    }

    /** 이 전략에 나온 판결들. 새것이 먼저다. */
    List<Judgement> history(long id) {
        return db.sql("SELECT (l.created_at AT TIME ZONE 'Asia/Seoul')::date AS day, l.verdict, l.draft, " + EXCESS
                + " AS excess FROM verdict_ledger l WHERE l.strategy_id = ? ORDER BY l.id DESC LIMIT 20").param(id)
                .query(Judgement.class).list();
    }

    Optional<String> track(long id) {
        return db.sql("SELECT page::text FROM track_pages WHERE strategy_id = ? ORDER BY kind = 'live' DESC, as_of DESC LIMIT 1")
                .param(id).query(String.class).optional();
    }
}
