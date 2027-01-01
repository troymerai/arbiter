"""판결이 나온 전략을 규칙대로 계속 굴려 보고, 통과한 것만 모아 모의 포트폴리오를 만든다.

- 숫자는 engine이 계산한다. 여기서는 모으고, 글자로 바꾸고, 저장한다.
- 같은 날을 다시 돌리면 같은 값으로 덮어쓴다.
- 회원이 낸 전략은 이름을 싣지 않고, 묶음의 평균에도 세 개가 넘을 때만 넣는다.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from itertools import groupby

import numpy as np
import polars as pl
from psycopg.types.json import Jsonb

from arbiter.agents.graph import VERDICT_KO
from arbiter.contracts import (
    Holding,
    PageRow,
    PortfolioPage,
    StrategySpec,
    TrackPage,
    TrackRow,
    Universe,
)
from arbiter.engine import metrics
from arbiter.engine.costs import Costs
from arbiter.engine.evaluate import _bounds, _riskfree
from arbiter.engine.panel import Panel, build_panel
from arbiter.engine.portfolio import BASE, Sleeve, average, risk_shares, run_portfolio, sharpe_error
from arbiter.engine.simulate import Run, simulate
from arbiter.jobs.verify import kind_of
from arbiter.market.store import Market, SealError, load_clean, load_index
from arbiter.settings import load_config

INDEX_KO = "코스피"
FEW = 3  # 회원 전략이 이보다 적으면 묶음에 넣지 않는다. 누구 것인지 짐작할 수 있기 때문이다
REPLAY_NOTE = ("{year}년을 다시 돌려 본 연습이다. 판결할 때 이미 본 기간이라 성과의 증거가 아니다. "
               "계산과 화면을 확인하는 데만 쓴다.")
CAUTIONS = ["실제 돈으로 사고팔지 않는 모의 계산이다. 매매를 권하지 않는다.",
            "과거 성과는 앞으로의 수익을 보장하지 않는다. 몇 달 치 성과로는 전략이 좋은지 나쁜지 말할 수 없다.",
            "주식의 현금 배당은 넣지 않았다. 시장지수도 배당을 뺀 값이다."]


@dataclass(frozen=True)
class Judged:
    """판결이 나온 전략 하나. 봉인 구간을 보기 전의 통과는 아직 초안이라 포트폴리오에 담지 않는다."""

    strategy_id: int
    name: str
    shared: bool                 # ARBITER가 낸 전략. 이름을 모두에게 보인다
    joins: bool                  # 회원이 포트폴리오에 넣어도 좋다고 했나
    verdict: str
    draft: bool
    first_on: dt.date            # 첫 판결이 나온 날
    last_on: dt.date             # 마지막 판결이나 재심사가 나온 날
    spec: StrategySpec
    report: dict                 # 마지막 판결 보고서
    worst: float                 # 첫 판결 때 백테스트의 최대 낙폭
    spans: tuple[tuple[dt.date, dt.date | None], ...] = ()  # 통과 상태였던 기간


@dataclass(frozen=True)
class Tracked:
    judged: Judged
    run: Run
    values: np.ndarray      # 굴리기 시작하기 전날이 1
    benchmark: np.ndarray
    panel: Panel


ROWS = """
SELECT s.id, s.name, s.shared, s.joins, l.verdict, l.draft, (l.created_at AT TIME ZONE 'Asia/Seoul')::date, l.report,
       (l.result #>> '{runs,base,strategy,max_drawdown}')::float8
FROM strategies s JOIN verdict_ledger l ON l.strategy_id = s.id
WHERE l.result ? 'runs' ORDER BY s.id, l.id"""


def judged_strategies(conn) -> list[Judged]:
    out = []
    for sid, group in groupby(conn.execute(ROWS).fetchall(), key=lambda r: r[0]):
        rows, spans = list(group), []
        for r in rows:
            passed, day = r[4] == "pass" and not r[5], r[6]
            if passed and (not spans or spans[-1][1]):
                spans.append((day, None))
            elif not passed and spans and spans[-1][1] is None:
                spans[-1] = (spans[-1][0], day)
        first, last = rows[0], rows[-1]
        out.append(Judged(sid, last[1], last[2], last[3], last[4], last[5], first[6], last[6],
                          StrategySpec.model_validate(last[7]["spec"]), last[7], first[8], tuple(spans)))
    return out


def track(judged: Judged, market: Market, start: dt.date, end: dt.date, panels: dict) -> Tracked:
    key = (judged.spec.universe, end)
    if key not in panels:
        panels[key] = build_panel(market, judged.spec.universe, end)
    panel, costs = panels[key], Costs.load()
    first, last = _bounds(panel, start, end)
    if (key, start) not in panels:
        panels[key, start] = simulate(panel, None, costs, first, last)
    run = simulate(panel, judged.spec.rule, costs, first, last)
    return Tracked(judged, run, run.equity, panels[key, start].equity, panel)


# ---- 글자로 바꾸기

def pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _ratio(value: float | None, days: int, error: bool) -> str:
    if value is None:
        return "-"
    return f"{value:.2f} (±{sharpe_error(value, days):.1f})" if error else f"{value:.2f}"


def metric_table(lines: list[np.ndarray], dates: list[dt.date], rf: np.ndarray, cfg: dict) -> list[list[str]]:
    """줄마다 지표 이름과 각 선의 값. 1년이 안 되면 연수익률로 바꾸지 않고 그 기간의 수익률만 적는다."""
    days = len(dates) - 1
    got = [metrics.compute(x, rf, dates[0], dates[-1]) for x in lines]
    early = " (1년이 안 돼 아직 판단하기 이르다)" if days < cfg["early_days"] else ""
    rows = [["수익률", *(pct(m.total_return) for m in got)]]
    if days >= cfg["early_days"]:
        rows.append(["연수익률", *(pct(m.cagr) for m in got)])
    return [*rows, ["변동성", *(pct(m.volatility) for m in got)], ["최대 낙폭", *(pct(m.max_drawdown) for m in got)],
            ["샤프 비율" + early, *(_ratio(m.sharpe, days, not early) for m in got)],
            ["소르티노 비율" + early, *(_ratio(m.sortino, days, False) for m in got)]]


def by_period(lines: list[np.ndarray], dates: list[dt.date], how: str) -> list[list[str]]:
    """연도별이나 월별 수익률. 마지막 칸은 첫 선에서 둘째 선을 뺀 값이다."""
    keys = [d.strftime(how) for d in dates[1:]]
    rows, begin = [], 0
    for i, k in enumerate(keys, 1):
        if i == len(keys) or keys[i] != k:
            got = [float(x[i] / x[begin] - 1) for x in lines]
            rows.append([k, *(pct(g) for g in got), f"{round((got[0] - got[1]) * 100, 1) + 0.0:+.1f}%p"])
            begin = i
    return rows


def drawdowns(dates: list[dt.date], a: np.ndarray, b: np.ndarray) -> list[tuple[dt.date, float, float]]:
    low = [x / np.maximum.accumulate(x) for x in (a, b)]
    return [(d, round(float(p), 5), round(float(q), 5)) for d, p, q in zip(dates, *low, strict=True)]


def curve(dates: list[dt.date], a: np.ndarray, b: np.ndarray) -> list[tuple[dt.date, float, float]]:
    return [(d, round(float(p / a[0]), 5), round(float(q / b[0]), 5)) for d, p, q in zip(dates, a, b, strict=True)]


def next_review(day: dt.date, months: list[int]) -> dt.date:
    """다음 재심사 달의 첫날. 거래일이 아니면 그 뒤 첫 거래일에 한다."""
    later = [dt.date(y, m, 1) for y in (day.year, day.year + 1) for m in months]
    return min(d for d in later if d > day)


def verdict_text(j: Judged) -> str:
    return VERDICT_KO[j.verdict] + (" (봉인 구간 확인 전)" if j.verdict == "pass" and j.draft else "")


def track_page(t: Tracked, dates: list[dt.date], index: np.ndarray, rf: np.ndarray, names: dict[str, str], kind: str,
               note: str, cfg: dict) -> TrackPage:
    j, run, last = t.judged, t.run, len(t.panel.dates) - 1
    amount = run.shares * np.nan_to_num(t.panel.close[last])
    order = [i for i in np.argsort(-amount) if amount[i] > 0]
    call = lambda ids: [names.get(t.panel.codes[i], t.panel.codes[i]) for i in ids][:50]  # noqa: E731
    lines = [t.values, t.benchmark, index]
    return TrackPage(
        kind=kind, note=note, name=j.name, verdict=j.verdict, verdict_text=verdict_text(j), started=dates[1],
        as_of=dates[-1], columns=["전략", "같은 종목군 평균", INDEX_KO], metrics=metric_table(lines, dates, rf, cfg),
        months=by_period(lines[:2], dates, "%Y-%m"), equity=curve(dates, t.values, t.benchmark),
        drawdown=drawdowns(dates, t.values, t.benchmark),
        holdings=[Holding(code=t.panel.codes[i], name=names.get(t.panel.codes[i], t.panel.codes[i]),
                          weight=pct(amount[i] / run.equity[-1])) for i in order],
        signal_text="확정 신호. 다음 거래일 시가에 바뀐다." if run.firm else
        "임시 신호. 지금 순위로 다시 고른다면 이렇게 바뀐다. 정해진 날이 오기 전에는 달라질 수 있다.",
        joining=call(run.joining), leaving=call(run.leaving), next_review=next_review(dates[-1], cfg["review_months"]))


WHY = {"add": "통과해서 담았다", "drawdown": "백테스트 최대 낙폭의 1.5배를 넘게 잃어 뺐다",
       "review": "다시 심사해서 관문을 넘지 못해 뺐다"}


def portfolio_page(tracked: list[Tracked], dates: list[dt.date], index: np.ndarray, everyone: np.ndarray, rf: np.ndarray,
                   kind: str, note: str, version: str, cfg: dict) -> PortfolioPage:
    once: dict[str, Tracked] = {}  # 같은 규칙을 여럿이 냈어도 한 번만 센다. ARBITER가 낸 것이 먼저다
    for t in sorted(tracked, key=lambda t: (not t.judged.shared, t.judged.strategy_id)):
        once.setdefault(t.judged.spec.rule_hash(), t)
    alone = list(once.values())
    passed = [t for t in alone if t.judged.spans and (t.judged.shared or t.judged.joins)]
    label = {str(t.judged.strategy_id): t.judged.name if t.judged.shared else "회원이 낸 전략" for t in passed} | {
        BASE: f"{INDEX_KO} 지수"}
    book = run_portfolio(dates, index, [Sleeve(str(t.judged.strategy_id), t.values, t.judged.worst, t.judged.spans)
                                        for t in passed], Costs.load(), cfg)

    def group(verdict: str) -> np.ndarray | None:
        mine = [t for t in alone if t.judged.verdict == verdict]
        members = [t for t in mine if not t.judged.shared]
        return average([t.values for t in mine if t.judged.shared or len(members) >= FEW])

    lines = {"포트폴리오": book.values, INDEX_KO: index, "같은 종목군 평균": everyone}
    lines |= {k: v for k, v in (("보류된 전략 모음", group("hold")), ("기각된 전략 모음", group("reject"))) if v is not None}
    now, parts = book.weights[-1], risk_shares(book)
    moves = [np.diff(v) / v[:-1] for v in lines.values()]
    rest = "통과한 전략이 없어 모두 시장지수에 둔다." if len(now) == 1 else "통과한 전략에 쓰고 남은 몫이다."
    held = [PageRow(title=label[k], state="none", mark=pct(w), text=rest if k == BASE else "관문을 모두 넘은 전략이다.")
            for k, w in sorted(now.items(), key=lambda x: -x[1])]
    return PortfolioPage(
        kind=kind, note=note, started=dates[1], as_of=dates[-1], holdings=held,
        changes=[f"{d} {label[k]}: {WHY[why]}." for d, k, why in reversed(book.changes)][:20],
        columns=list(lines), metrics=metric_table(list(lines.values()), dates, rf, cfg),
        years=by_period(list(lines.values())[:2], dates, "%Y"), months=by_period(list(lines.values())[:2], dates, "%Y-%m"),
        equity=curve(dates, book.values, index), drawdown=drawdowns(dates, book.values, index),
        parts=[[label[k], pct(now.get(k, 0.0)), f"{gain * 100:+.1f}%p", pct(share)] for k, (gain, share) in parts.items()],
        correlations=[["", *lines], *([name, *(f"{np.corrcoef(a, b)[0, 1]:.2f}" for b in moves)]
                                      for name, a in zip(lines, moves, strict=True))],
        tracked=[TrackRow(strategy_id=t.judged.strategy_id, name=t.judged.name, verdict=t.judged.verdict,
                          verdict_text=verdict_text(t.judged),
                          text=f"수익률 {pct(t.values[-1] - 1)}, 같은 종목군 평균 {pct(t.benchmark[-1] - 1)}")
                 for t in tracked if t.judged.shared],
        next_review=next_review(dates[-1], cfg["review_months"]),
        rules=[f"관문을 모두 넘은 전략만 담는다. 똑같이 나누되 하나에 {cfg['cap']:.0%}까지 넣는다.",
               f"남는 몫과, 통과한 전략이 없을 때는 {INDEX_KO} 지수에 둔다.",
               "매주 마지막 거래일에 정하고 다음 거래일 종가에 바꾼다. 옮긴 금액마다 비용을 뺀다.",
               f"담은 뒤 잃은 폭이 백테스트 최대 낙폭의 {cfg['exit_drawdown']}배를 넘으면 뺀다.",
               "1월, 4월, 7월, 10월의 첫 거래일에 모든 전략을 다시 심사한다."],
        cautions=CAUTIONS,
        sources=f"시세와 지수 출처는 금융위원회와 공공데이터포털, 금리 출처는 한국은행이다. 자료 {version}.")


def build(judged: list[Judged], start: dt.date, end: dt.date, kind: str, note: str, load=load_clean, index_of=load_index,
          ) -> tuple[PortfolioPage, dict[int, TrackPage]]:
    cfg = load_config("portfolio.yaml")
    markets = {k: load(k) for k in {"stock"} | {kind_of(j.spec) for j in judged}}
    if kind == "replay":  # 판결이 그 전해 마지막 날 나왔다고 치고 굴린다
        judged = [replace(j, spans=((start, None),) if j.verdict == "pass" and not j.draft else ()) for j in judged]
    panels: dict = {}
    tracked = [track(j, markets[kind_of(j.spec)], start, end, panels) for j in judged]
    stock = panels.get((Universe(), end)) or build_panel(markets["stock"], Universe(), end)
    first, last = _bounds(stock, start, end)
    dates = stock.dates[first - 1: last + 1]
    everyone = simulate(stock, None, Costs.load(), first, last).equity
    line = pl.DataFrame({"date": dates}).join(index_of(cfg["base"]), on="date", how="left", maintain_order="left")["close"]
    if line.null_count() or any(t.panel.dates[-len(dates):] != dates for t in tracked):
        raise ValueError("시세와 지수의 날짜가 맞지 않습니다")
    index = line.to_numpy() / line[0]
    rf = _riskfree(markets["stock"], dates[1:])
    names = {}
    for m in markets.values():
        names |= dict(m.prices.filter(pl.col("date") == dates[-1]).select("code", "name").iter_rows())
    pages = {t.judged.strategy_id: track_page(t, dates, index, rf, names, kind, note, cfg) for t in tracked}
    return portfolio_page(tracked, dates, index, everyone, rf, kind, note, markets["stock"].version, cfg), pages


def replay(conn, year: int = 2025) -> tuple[PortfolioPage, dict[int, TrackPage]]:
    return build(judged_strategies(conn), dt.date(year, 1, 1), dt.date(year, 12, 31), "replay",
                 REPLAY_NOTE.format(year=year))


def live(conn, load=None, index_of=None) -> tuple[PortfolioPage, dict[int, TrackPage]]:
    """실제 추적. 250일 지표를 채우려면 2026년 가격이 필요한데 그 구간은 봉인돼 있어, 읽는 함수를 아직 두지 않았다."""
    if load is None:
        raise SealError("2026년 가격을 신호 계산에 써도 된다는 허락을 받고 segments.v2.yaml을 만든 뒤에 시작한다")
    markets = {"stock": load("stock"), "etf": load("etf")}
    end = min(m.prices["date"].max() for m in markets.values())
    return build(judged_strategies(conn), dt.date.fromisoformat(load_config("portfolio.yaml")["live_from"]), end, "live", "",
                 markets.__getitem__, index_of)


def store(conn, page: PortfolioPage, tracks: dict[int, TrackPage]) -> None:
    with conn.transaction():
        conn.execute("INSERT INTO portfolio_pages (kind, as_of, page) VALUES (%s, %s, %s) ON CONFLICT (kind, as_of) "
                     "DO UPDATE SET page = excluded.page, made_at = now()",
                     (page.kind, page.as_of, Jsonb(page.model_dump(mode="json"))))
        for sid, t in tracks.items():
            conn.execute("INSERT INTO track_pages (strategy_id, kind, as_of, page) VALUES (%s, %s, %s, %s) "
                         "ON CONFLICT (strategy_id, kind, as_of) DO UPDATE SET page = excluded.page, made_at = now()",
                         (sid, t.kind, t.as_of, Jsonb(t.model_dump(mode="json"))))
