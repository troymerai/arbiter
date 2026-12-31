from __future__ import annotations

import json

from arbiter.contracts import VerdictReport
from arbiter.jobs.report_html import render
from arbiter.settings import REPO

EX = REPO / "contracts" / "examples"


def test_report_page_escapes_model_text():
    data = json.loads((EX / "verdict-report.fake.json").read_text(encoding="utf-8"))
    result = json.loads((EX / "backtest-result.fake.json").read_text(encoding="utf-8"))
    data["headline"] = "<script>alert(1)</script>"
    page = render(VerdictReport.model_validate(data), result, {}, ["<b>x</b>"])
    assert "<script>alert" not in page and "&lt;b&gt;x" in page
    assert "봉인 구간(2026년)은 아직 열지 않음" in page
