-- 탐색 에이전트가 낸 규칙을 실패까지 모두 남긴다. 고치거나 지울 수 없다

CREATE TABLE explore_log (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id     text NOT NULL,
    name       text NOT NULL,
    reason     text NOT NULL,                  -- 왜 통할 것 같다고 했나
    rule_hash  text NOT NULL,
    family     text NOT NULL,
    spec       jsonb NOT NULL,
    outcome    text NOT NULL CHECK (outcome IN ('repeat', 'dev_fail', 'confirm_fail', 'candidate')),
    dev        jsonb,                          -- 탐색 구간의 숫자. 이미 해 본 규칙이면 비어 있다
    failed     text[],                         -- 확인 구간에서 못 넘은 관문 이름. 숫자는 적지 않는다
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX explore_log_rule ON explore_log (rule_hash);
CREATE TRIGGER explore_log_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON explore_log
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();
GRANT SELECT, INSERT ON explore_log TO arbiter_worker;
GRANT SELECT ON explore_log TO arbiter_web;
