"""매일 수집: 빠진 날 채우기, 늦게 올라온 날, 실패를 다루는 방법."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from arbiter.collect import backfill, daily, public_data
from arbiter.collect.public_data import DATASETS, CollectError, DayResult


class FakeApi:
    def __init__(self, have: dict[dt.date, int], broken: set[dt.date] = frozenset()):
        self.have, self.broken, self.calls, self.asked = have, broken, 0, []

    def fetch_day(self, dataset, day):
        self.calls += 1
        self.asked.append(day)
        if day in self.broken:
            raise CollectError("HTTP 500")
        rows = self.have.get(day, 0)
        if not rows:
            return DayResult(dataset, day, 0, None)
        path = backfill.raw_path(dataset, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return DayResult(dataset, day, rows, path)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(public_data, "RAW", tmp_path)
    monkeypatch.setattr(backfill, "EMPTY_DAYS", tmp_path / "empty_days.json")
    config = {"data_go_kr": {"first_date": "2026-12-21", "datasets": {s: {"min_rows": 5} for s in DATASETS}}}
    monkeypatch.setattr(backfill, "load_config", lambda _: config)
    monkeypatch.setattr(daily, "load_config", lambda _: config)
    sent = []
    monkeypatch.setattr(daily, "notify", sent.append)
    return tmp_path, sent


class Log:
    def __init__(self):
        self.rows, self.lines = [], []

    def __call__(self, result, dataset, day, status):
        self.rows.append((day, dataset, status))

    def close(self):
        pass


def go(api, today, log, rebuilt):
    return daily.run_daily(today, log=log.lines.append, api=api, recorder=log,
                           rebuild=lambda d: rebuilt.append(d) or "판")


D = {n: dt.date(2026, 12, n) for n in range(21, 32)}


def test_fills_every_missing_day_then_asks_only_for_what_is_missing(folder):
    log, rebuilt = Log(), []
    api = FakeApi({D[n]: 10 for n in (21, 22, 23, 24, 28, 29)})
    assert go(api, D[30], log, rebuilt) == 0
    assert rebuilt == [D[30]] and (D[24], "stock", "ok") in log.rows
    assert json.loads((folder[0] / "empty_days.json").read_text()) == ["2026-12-25"]  # 뒤 날짜가 있으니 휴장
    again = FakeApi({})
    assert go(again, D[30], log, rebuilt) == 0
    assert set(again.asked) == {D[25], D[30]} and rebuilt == [D[30]]  # 새로 받은 것이 없으면 다시 만들지 않는다


def test_a_day_that_arrives_late_is_not_frozen_as_a_holiday(folder):
    log, rebuilt = Log(), []
    go(FakeApi({D[21]: 10, D[23]: 10}), D[23], log, rebuilt)
    assert "2026-12-22" in (folder[0] / "empty_days.json").read_text()
    go(FakeApi({D[22]: 10, D[24]: 10}), D[24], log, rebuilt)
    assert "2026-12-22" not in (folder[0] / "empty_days.json").read_text()
    assert backfill.raw_path("stock", D[22]).exists()


def test_failure_is_reported_and_retried_next_time(folder):
    log, rebuilt = Log(), []
    assert go(FakeApi({D[21]: 10, D[23]: 10}, broken={D[22]}), D[23], log, rebuilt) == 1
    assert folder[1] and "2026-12-22" in folder[1][0]
    assert D[22] in backfill.missing_days(D[21], D[23])


def test_too_few_rows_and_late_data_are_problems(folder):
    log = Log()
    assert go(FakeApi({D[21]: 2}), D[22], log, []) == 1
    assert "너무 적습니다" in folder[1][0]
    report = {"failed": [], "stopped": False, "pending": ["2026-12-22"]}
    assert daily.problems(report, D[23]) == [] and daily.problems(report, D[30])


def test_error_text_never_carries_a_key(monkeypatch):
    from arbiter import settings

    monkeypatch.setattr(settings, "_env", lambda: {"DATA_GO_KR_API_KEY": "abc+def/ghi=="})
    text = settings.redact("GET ?serviceKey=abc%2Bdef%2Fghi%3D%3D 그리고 abc+def/ghi==")
    assert "abc" not in text
