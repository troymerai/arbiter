-- 로그인 유지, 비밀번호 다시 정하기
CREATE TABLE logins (                            -- 로그인을 유지하는 브라우저. 쿠키에 든 글자는 해시만 남긴다
    token_hash text PRIMARY KEY,
    member_id  bigint NOT NULL REFERENCES members (id),
    made_at    timestamptz NOT NULL DEFAULT now(),
    until      timestamptz NOT NULL
);
CREATE INDEX logins_member ON logins (member_id);

CREATE TABLE resets (                            -- 비밀번호를 다시 정하는 일회용 코드
    code_hash  text PRIMARY KEY,
    member_id  bigint NOT NULL REFERENCES members (id),
    created_by bigint REFERENCES members (id),   -- 비어 있으면 운영자가 PC에서 명령으로 만든 것 (ops/reset-code.ps1)
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    used_at    timestamptz
);
CREATE INDEX resets_member ON resets (member_id);

-- 운영자만 다른 회원의 코드를 만든다. 팀원은 남의 전략을 볼 수 없어서 남의 비밀번호도 바꿀 수 없어야 한다.
-- 콘솔에 나온 첫 초대 코드로 가입한 사람이 운영자다.
ALTER TABLE members ADD COLUMN operator boolean NOT NULL DEFAULT false;
UPDATE members SET operator = true
WHERE role = 'TEAM' AND id IN (SELECT used_by FROM invites WHERE created_by IS NULL AND used_by IS NOT NULL);

GRANT SELECT, INSERT, UPDATE, DELETE ON logins TO arbiter_web;
GRANT SELECT, INSERT, UPDATE ON resets TO arbiter_web;
