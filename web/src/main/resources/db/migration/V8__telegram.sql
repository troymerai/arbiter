-- 텔레그램 개인 메시지. 회원이 화면에서 만든 일회용 코드를 봇에게 보내면 작업 서버가 대화방을 잇는다.

CREATE TABLE telegram_bot (                       -- 작업 서버가 적는 봇 이름과, 어디까지 읽었는지
    one         boolean PRIMARY KEY DEFAULT true CHECK (one),
    username    text NOT NULL,
    next_update bigint NOT NULL DEFAULT 0
);

CREATE TABLE telegram_links (
    member_id  bigint PRIMARY KEY REFERENCES members (id),
    code_hash  text UNIQUE,                       -- 일회용 코드의 SHA-256. 쓰고 나면 비운다
    code_until timestamptz,
    chat_id    bigint,                            -- 이어진 대화방. 웹은 읽을 수 없다
    linked_at  timestamptz,
    market     text NOT NULL DEFAULT 'change' CHECK (market IN ('off', 'change', 'daily')),
    verdicts   boolean NOT NULL DEFAULT true
);
GRANT SELECT, INSERT, UPDATE ON telegram_bot TO arbiter_worker;
GRANT SELECT (username) ON telegram_bot TO arbiter_web;
GRANT SELECT, UPDATE (code_hash, code_until, chat_id, linked_at), DELETE ON telegram_links TO arbiter_worker;
GRANT SELECT (member_id, code_hash, code_until, linked_at, market, verdicts), INSERT (member_id, code_hash, code_until),
    UPDATE (code_hash, code_until, market, verdicts), DELETE ON telegram_links TO arbiter_web;
