-- 모의 포트폴리오, 전략 따라가기, 분기 재심사

INSERT INTO members (email, password_hash, display_name, role)     -- 고전 전략과 탐색 에이전트의 전략 주인. 로그인할 수 없다
VALUES ('system@arbiter.invalid', '{bcrypt}!', 'ARBITER', 'TEAM');

ALTER TABLE strategies ADD COLUMN shared boolean NOT NULL DEFAULT false;  -- ARBITER가 낸, 모두에게 보이는 전략인가
ALTER TABLE strategies ADD COLUMN joins boolean NOT NULL DEFAULT false;   -- 회원이 통과한 전략을 포트폴리오에 넣어도 좋다고 했나
GRANT UPDATE (joins) ON strategies TO arbiter_web;

-- 작업 서버는 회원의 전략을 만들 수 없다. 이 함수로 ARBITER의 전략만 더한다
CREATE FUNCTION add_system_strategy(s_name text, s_family text, s_spec jsonb, s_rule_hash text) RETURNS bigint
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    INSERT INTO strategies (owner_id, name, family, version, spec, rule_hash, shared)
    SELECT m.id, s_name, s_family, coalesce((s_spec ->> 'version')::int, 1), s_spec, s_rule_hash, true
    FROM members m WHERE m.email = 'system@arbiter.invalid'
      AND NOT EXISTS (SELECT 1 FROM strategies x WHERE x.owner_id = m.id AND x.rule_hash = s_rule_hash);
    SELECT x.id FROM strategies x JOIN members m ON m.id = x.owner_id
    WHERE m.email = 'system@arbiter.invalid' AND x.rule_hash = s_rule_hash;
$$;
REVOKE ALL ON FUNCTION add_system_strategy FROM PUBLIC;
GRANT EXECUTE ON FUNCTION add_system_strategy TO arbiter_worker;

ALTER TABLE verdict_ledger ADD COLUMN kind text NOT NULL DEFAULT 'first'
    CHECK (kind IN ('first', 'final', 'review'));                  -- 첫 판결, 봉인 구간까지 본 판결, 분기 재심사
CREATE INDEX verdict_ledger_strategy ON verdict_ledger (strategy_id, id);

CREATE TABLE portfolio_pages (                                     -- contracts의 portfolio-page. 같은 날을 다시 계산하면 덮어쓴다
    kind       text NOT NULL CHECK (kind IN ('live', 'replay')),
    as_of      date NOT NULL,
    page       jsonb NOT NULL,
    made_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (kind, as_of)
);
CREATE TABLE track_pages (                                         -- contracts의 track-page
    strategy_id bigint NOT NULL REFERENCES strategies (id),
    kind        text NOT NULL CHECK (kind IN ('live', 'replay')),
    as_of       date NOT NULL,
    page        jsonb NOT NULL,
    made_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (strategy_id, kind, as_of)
);
CREATE TABLE follows (
    member_id   bigint NOT NULL REFERENCES members (id),
    strategy_id bigint NOT NULL REFERENCES strategies (id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (member_id, strategy_id)
);
GRANT SELECT, INSERT, UPDATE ON portfolio_pages, track_pages TO arbiter_worker;
GRANT SELECT ON portfolio_pages, track_pages TO arbiter_web;
GRANT SELECT, INSERT, DELETE ON follows TO arbiter_web;
