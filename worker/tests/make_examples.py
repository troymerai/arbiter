"""contracts/examples의 가짜 결과와 가짜 보고서를 다시 만든다. 가짜 시세와 가짜 모델만 쓴다.

실행: uv run python -m tests.make_examples
"""

from __future__ import annotations

import datetime as dt
import json
import tempfile
from dataclasses import replace
from pathlib import Path

import polars as pl

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.graph import Flow, start_state
from arbiter.agents.rule_shapes import Interpretation
from arbiter.contracts import StrategySpec, VerdictReport
from arbiter.jobs.interpret import propose
from arbiter.jobs.portfolio import Judged, build
from arbiter.jobs.report_page import make_page
from arbiter.market_now.page import build as market_build
from arbiter.market_now.page import build_flows
from arbiter.settings import REPO

from .conftest import random_market
from .fake_llm import FakeLLM
from .fake_now import FakeConn, fake_now


def main() -> None:
    folder = REPO / "contracts" / "examples"
    market = random_market.__wrapped__() if hasattr(random_market, "__wrapped__") else random_market._get_wrapped_function()()
    raw = json.loads((folder / "strategy-spec.high250.json").read_text(encoding="utf-8"))
    raw["name"] += " (가짜 자료)"
    spec = StrategySpec.model_validate(raw)
    tester = SegmentBacktester(market, "confirm", dt.date(2022, 1, 1), dt.date(2025, 9, 30))
    with tempfile.TemporaryDirectory() as tmp:
        out = Flow(FakeLLM(), tester, Path(tmp)).build().invoke(start_state("fake-0001", spec))
    out["report"]["versions"]["code"] = "example"
    page = make_page(VerdictReport.model_validate(out["report"]), out["result"], out["checks"]).model_dump(mode="json")
    page["equity"] = page["equity"][::20]
    made = Interpretation(name="신고가 돌파", rule=spec.rule, interpretations=["한 달은 20거래일로 본다."],
                          questions=["며칠 동안의 신고가인가?"])
    proposal = propose(made, "신고가에 사서 한 달 뒤에 판다", [], None).model_dump(mode="json")
    proposal["spec"]["rule_fixed_on"] = "2026-12-31"
    day = dt.date(2024, 6, 3)
    at = pl.int_range(pl.len())
    index = pl.DataFrame({"date": market.prices["date"].unique().sort()}).with_columns(
        close=100.0 * 1.0002**at * (1 + 0.03 * (at / 9).sin()))
    judged = Judged(1, raw["name"], True, False, "reject", True, day, day, spec, out["report"], -0.3)
    other = spec.model_copy(update={"rule": spec.rule.model_copy(update={"max_positions": 10})})
    passed = replace(judged, strategy_id=2, name="통과한 전략 (가짜 자료)", spec=other, verdict="pass", draft=False)
    whole, tracks = build([judged, passed],
                          dt.date(2024, 12, 1), dt.date(2025, 9, 30), "replay", "가짜 자료로 만든 예시다.",
                          load=lambda kind: market, index_of=lambda name: index)
    whole, track = (x.model_dump(mode="json") for x in (whole, tracks[1]))
    for p in (whole, track):
        p["equity"], p["drawdown"] = p["equity"][::20], p["drawdown"][::20]
    now = fake_now()
    market_page = market_build(now, FakeConn(now))
    flows = build_flows(now, market_page).model_dump(mode="json")
    market_page = market_page.model_dump(mode="json")
    market_page["trend"], market_page["mood_line"] = market_page["trend"][::20], market_page["mood_line"][::20]
    for name, data in (("market-page.fake.json", market_page), ("market-flows.fake.json", flows), ("portfolio-page.fake.json", whole), ("track-page.fake.json", track), ("backtest-result.fake.json", out["result"]), ("verdict-report.fake.json", out["report"]),
                       ("report-page.fake.json", page), ("proposal.fake.json", proposal)):
        (folder / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(name)


if __name__ == "__main__":
    main()
