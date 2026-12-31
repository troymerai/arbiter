"""contracts/examples의 가짜 결과와 가짜 보고서를 다시 만든다. 가짜 시세와 가짜 모델만 쓴다.

실행: uv run python -m tests.make_examples
"""

from __future__ import annotations

import datetime as dt
import json
import tempfile
from pathlib import Path

from arbiter.agents.backtester import SegmentBacktester
from arbiter.agents.graph import Flow, start_state
from arbiter.contracts import StrategySpec
from arbiter.settings import REPO

from .conftest import random_market
from .fake_llm import FakeLLM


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
    for name, data in (("backtest-result.fake.json", out["result"]), ("verdict-report.fake.json", out["report"])):
        (folder / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(name)


if __name__ == "__main__":
    main()
