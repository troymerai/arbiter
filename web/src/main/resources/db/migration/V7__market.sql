-- 시장 상태 화면. 수급(flows)은 약관 때문에 칸을 나눠 두었다. 밖에 공개할 때는 웹이 이 칸을 읽지 않게 한다

CREATE TABLE market_pages (
    as_of      date PRIMARY KEY,                 -- 자료의 마지막 거래일. 같은 날을 다시 계산하면 덮어쓴다
    page       jsonb NOT NULL,                   -- contracts의 market-page
    flows      jsonb,                            -- contracts의 market-flows. 아직 오지 않았으면 비운다
    made_at    timestamptz NOT NULL DEFAULT now()
);
GRANT SELECT, INSERT, UPDATE ON market_pages TO arbiter_worker;
GRANT SELECT ON market_pages TO arbiter_web;
