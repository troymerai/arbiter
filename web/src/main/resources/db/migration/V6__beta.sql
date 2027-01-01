-- 베타 준비: 안내에 동의한 기록과, 뒤에서 도는 일들이 마지막으로 움직인 때

ALTER TABLE members ADD COLUMN agreed int NOT NULL DEFAULT 0;      -- 동의한 안내문의 판 번호. 0은 아직
ALTER TABLE members ADD COLUMN agreed_at timestamptz;

CREATE TABLE beats (
    name text PRIMARY KEY,                     -- worker, collect, explore, portfolio, backup
    at   timestamptz NOT NULL DEFAULT now(),
    ok   boolean NOT NULL DEFAULT true,
    note text NOT NULL DEFAULT ''
);
GRANT SELECT, INSERT, UPDATE ON beats TO arbiter_worker;
GRANT SELECT ON beats TO arbiter_web;
