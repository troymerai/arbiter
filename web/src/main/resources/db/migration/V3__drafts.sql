-- 말로 전략 입력: 회원이 적은 글(drafts)을 작업 서버가 규칙으로 옮기고, 회원이 확인하면 검증 대기열로 간다

CREATE TABLE drafts (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id     bigint NOT NULL REFERENCES members (id),
    text         text NOT NULL CHECK (length(text) BETWEEN 1 AND 1000),
    answers      jsonb NOT NULL DEFAULT '[]',  -- 되물은 것과 답: [{"question": "...", "answer": "..."}]
    status       text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'ready', 'failed')),
    attempts     int  NOT NULL DEFAULT 0,
    worker       text,
    heartbeat_at timestamptz,
    proposal     jsonb,                        -- contracts의 proposal
    created_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz
);
CREATE INDEX drafts_waiting ON drafts (id) WHERE status IN ('queued', 'running');
GRANT SELECT, INSERT ON drafts TO arbiter_web;
GRANT SELECT, UPDATE (status, attempts, worker, heartbeat_at, proposal, finished_at) ON drafts TO arbiter_worker;

ALTER TABLE strategies ADD COLUMN draft_id bigint UNIQUE REFERENCES drafts (id);  -- 글 하나로 한 번만 맡긴다
ALTER TABLE strategies ADD COLUMN rule_hash text;                                 -- 내가 이미 낸 규칙인지 찾는 데 쓴다
CREATE INDEX strategies_rule ON strategies (owner_id, rule_hash);

ALTER TABLE verdict_ledger ADD COLUMN reused_from bigint REFERENCES verdict_ledger (id);  -- 같은 규칙의 앞선 판결을 그대로 쓴 줄
CREATE INDEX verdict_ledger_rule ON verdict_ledger (rule_hash);
