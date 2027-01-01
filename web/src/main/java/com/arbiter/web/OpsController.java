package com.arbiter.web;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;

/** 운영자가 보는 기록. 팀원만 볼 수 있다(SecurityConfig). 회원의 이름, 글, 전략 내용은 싣지 않는다. */
@Controller
class OpsController {

    /** late: 와야 할 때가 지났는데 소식이 없다. */
    record Beat(String name, LocalDateTime at, boolean ok, boolean late, String note) {
    }

    record Failure(long id, int attempts, LocalDateTime at, String error) {
    }

    record Feed(String dataset, LocalDate day, LocalDateTime at, long failed) {
    }

    record Counts(long members, long waiting, long done, long failed, Double minutes, long ideas, long candidates) {
    }

    private final JdbcClient db;

    OpsController(JdbcClient db) {
        this.db = db;
    }

    @GetMapping("/ops")
    String show(Model model) {
        model.addAttribute("counts", db.sql("""
                SELECT (SELECT count(*) FROM members WHERE email <> 'system@arbiter.invalid') AS members,
                       count(*) FILTER (WHERE status IN ('queued', 'running')) AS waiting,
                       count(*) FILTER (WHERE status = 'done' AND finished_at > now() - interval '7 days') AS done,
                       count(*) FILTER (WHERE status = 'failed' AND finished_at > now() - interval '7 days') AS failed,
                       (avg(extract(epoch FROM finished_at - started_at))
                           FILTER (WHERE status = 'done' AND finished_at > now() - interval '7 days') / 60)::float8 AS minutes,
                       (SELECT count(*) FROM explore_log WHERE outcome <> 'repeat') AS ideas,
                       (SELECT count(*) FROM explore_log WHERE outcome = 'candidate') AS candidates
                FROM verify_queue""").query(Counts.class).single());
        List<Beat> beats = db.sql("""
                SELECT name, at AT TIME ZONE 'Asia/Seoul' AS at, ok, note,
                       now() - at > CASE name WHEN 'worker' THEN interval '10 minutes' WHEN 'collect' THEN interval '4 days' WHEN 'market' THEN interval '5 days' WHEN 'explore' THEN interval '8 days'
                                    WHEN 'backup' THEN interval '26 hours' ELSE interval '100 years' END AS late
                FROM beats ORDER BY name""").query(Beat.class).list();
        long bad = beats.stream().filter(b -> !b.ok() || b.late()).count();
        model.addAttribute("beats", beats);
        model.addAttribute("head", beats.isEmpty() ? "아직 돌아간 작업이 없어요" : bad == 0 ? "모두 잘 돌아가고 있어요" : "확인할 작업이 " + bad + "개 있어요");
        model.addAttribute("feeds", db.sql("""
                SELECT dataset, max(day) FILTER (WHERE status = 'ok') AS day, max(at) AT TIME ZONE 'Asia/Seoul' AS at,
                       count(*) FILTER (WHERE status = 'failed' AND at > now() - interval '7 days') AS failed
                FROM collect_log GROUP BY dataset ORDER BY dataset""").query(Feed.class).list());
        model.addAttribute("failures", db.sql("""
                SELECT id, attempts, coalesce(finished_at, heartbeat_at) AT TIME ZONE 'Asia/Seoul' AS at, error
                FROM verify_queue WHERE error IS NOT NULL ORDER BY id DESC LIMIT 20""").query(Failure.class).list());
        return "ops";
    }
}
