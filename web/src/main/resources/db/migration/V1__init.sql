-- 주인을 나눈다: 회원, 초대, 전략, 대기열은 웹(arbiter_web)이, 수집 기록과 검증 결과는 작업 서버(arbiter_worker)가 쓴다.
-- 기록장 두 개는 어느 쪽도 고치거나 지울 수 없다. 권한과 트리거로 두 번 막는다.

CREATE TABLE members (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email         text NOT NULL UNIQUE CHECK (email = lower(email)),
    password_hash text NOT NULL,
    display_name  text NOT NULL,
    role          text NOT NULL DEFAULT 'MEMBER' CHECK (role IN ('MEMBER', 'TEAM')),
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE invites (
    code_hash  text PRIMARY KEY,               -- 초대 코드의 SHA-256. 코드 원문은 저장하지 않는다
    role       text NOT NULL DEFAULT 'MEMBER' CHECK (role IN ('MEMBER', 'TEAM')),
    created_by bigint REFERENCES members (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    used_by    bigint REFERENCES members (id),
    used_at    timestamptz
);

CREATE TABLE strategies (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id   bigint NOT NULL REFERENCES members (id),
    name       text NOT NULL,
    family     text NOT NULL,
    version    int  NOT NULL,
    spec       jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE verify_queue (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    strategy_id  bigint NOT NULL REFERENCES strategies (id),
    status       text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    attempts     int  NOT NULL DEFAULT 0,
    worker       text,
    heartbeat_at timestamptz,
    finished_at  timestamptz,
    error        text,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX verify_queue_waiting ON verify_queue (id) WHERE status IN ('queued', 'running');

CREATE TABLE verdict_ledger (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    queue_id    bigint REFERENCES verify_queue (id),
    strategy_id bigint REFERENCES strategies (id),
    rule_hash   text NOT NULL,
    family      text NOT NULL,
    verdict     text NOT NULL CHECK (verdict IN ('pass', 'hold', 'reject')),
    draft       boolean NOT NULL,
    report      jsonb NOT NULL,
    result      jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE trial_ledger (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    family       text NOT NULL,
    rule_hash    text NOT NULL,
    segment      text NOT NULL,
    result_id    text NOT NULL,
    data_version text NOT NULL,
    excess_cagr  double precision NOT NULL,
    gates        jsonb NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX trial_ledger_once ON trial_ledger (family, segment, result_id);  -- 같은 결과는 계열마다 한 번만 센다

CREATE TABLE collect_log (
    id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset text NOT NULL,
    day     date NOT NULL,
    rows    int,
    status  text NOT NULL,                     -- ok, empty, failed
    message text,
    at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX collect_log_day ON collect_log (day, dataset);

CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% 기록은 고치거나 지울 수 없습니다', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER verdict_ledger_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON verdict_ledger
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();
CREATE TRIGGER trial_ledger_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON trial_ledger
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

GRANT SELECT, INSERT, UPDATE ON members, invites TO arbiter_web;
GRANT SELECT, INSERT ON strategies, verify_queue TO arbiter_web;
GRANT SELECT ON verdict_ledger, trial_ledger, collect_log TO arbiter_web;

GRANT SELECT ON strategies, verify_queue TO arbiter_worker;
GRANT UPDATE (status, attempts, worker, heartbeat_at, finished_at, error) ON verify_queue TO arbiter_worker;
GRANT SELECT, INSERT ON verdict_ledger, trial_ledger, collect_log TO arbiter_worker;

CREATE SCHEMA langgraph;                       -- 멈춘 검증을 이어 하는 데 쓰는 상태. LangGraph가 표를 만든다
GRANT USAGE, CREATE ON SCHEMA langgraph TO arbiter_worker;
