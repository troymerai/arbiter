-- 한 사람에게만 주는 링크. 만들고 여닫는 일은 이 PC의 ops/guest-link.ps1만 하고, 웹은 들어온 때만 적는다.
-- 손님도 회원 한 줄을 갖는다. 메일이 @arbiter.invalid라서 비밀번호로는 들어올 수 없다.
CREATE TABLE guest_links (
    member_id  bigint PRIMARY KEY REFERENCES members (id),
    token_hash text NOT NULL UNIQUE,             -- 링크에 든 글자의 SHA-256. 원문은 저장하지 않는다
    until      timestamptz NOT NULL,
    daily      int NOT NULL CHECK (daily > 0),   -- 하루에 맡길 수 있는 검증 수
    open       boolean NOT NULL DEFAULT false,   -- 끄면 이미 들어와 있던 창도 바로 닫힌다
    made_at    timestamptz NOT NULL DEFAULT now(),
    first_at   timestamptz,
    last_at    timestamptz,
    told_first boolean NOT NULL DEFAULT false,   -- 여기부터는 작업 서버가 운영자에게 어디까지 알렸는지다
    told_end   boolean NOT NULL DEFAULT false,
    told_job   bigint NOT NULL DEFAULT 0
);
GRANT SELECT, UPDATE (first_at, last_at) ON guest_links TO arbiter_web;
GRANT SELECT, UPDATE (told_first, told_end, told_job) ON guest_links TO arbiter_worker;
