-- 웹 보고서 화면: 화면에 보일 글자(page), 진행 단계, 걸린 시간, 본 보고서 표시

ALTER TABLE verdict_ledger ADD COLUMN page jsonb;            -- contracts의 report-page. 작업 서버가 만들고 웹은 그리기만 한다
ALTER TABLE verify_queue ADD COLUMN stage text;              -- 지금 하는 일. 진행 상태 칸에 보인다
ALTER TABLE verify_queue ADD COLUMN started_at timestamptz;
GRANT UPDATE (stage, started_at) ON verify_queue TO arbiter_worker;

CREATE TABLE report_seen (                                   -- 낸 사람이 결과를 봤나. 안 본 것만 알림으로 센다
    queue_id bigint PRIMARY KEY REFERENCES verify_queue (id),
    seen_at  timestamptz NOT NULL DEFAULT now()
);
GRANT SELECT, INSERT ON report_seen TO arbiter_web;
