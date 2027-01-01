"""통과한 전략을 합친 모의 포트폴리오. 숫자만 계산한다.

- 통과한 전략에 똑같이 나누되 하나에 최대 25%까지 넣고, 남는 몫은 기본 자산(시장지수)에 둔다.
- 매주 마지막 거래일 종가까지 보고 정하고, 다음 거래일 종가에 바꾼다. 옮긴 금액마다 비용을 뺀다.
- 담은 뒤 잃은 폭이 백테스트 최대 낙폭의 1.5배를 넘으면 그 주 갱신 때 뺀다.
- 뒷날 자료가 더 들어와도 앞날의 값은 바뀌지 않는다.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np

from arbiter.engine.costs import Costs

BASE = "base"


@dataclass(frozen=True)
class Sleeve:
    """전략 하나를 따로 굴린 계좌. values는 비용까지 뺀 값이고 dates와 길이가 같다."""

    key: str
    values: np.ndarray
    worst: float                 # 백테스트의 최대 낙폭 (0보다 작다)
    spans: tuple[tuple[dt.date, dt.date | None], ...]  # 통과한 날과, 다시 심사해서 떨어진 날. 다시 통과하면 하나 더 붙는다

    def span(self, day: dt.date) -> int | None:
        """그날 통과 상태면 몇 번째 통과인지."""
        return next((i for i, (a, b) in enumerate(self.spans) if a <= day and (b is None or day < b)), None)


@dataclass
class Book:
    values: np.ndarray
    weights: list[dict[str, float]]                 # 날마다 장이 끝난 뒤의 비중
    changes: list[tuple[dt.date, str, str]] = field(default_factory=list)  # 날짜, 전략, 까닭(add, drawdown, review)
    gains: dict[str, np.ndarray] = field(default_factory=dict)  # 전략마다 그날 더해 준 수익률
    cost: float = 0.0


def week_ends(dates: list[dt.date]) -> np.ndarray:
    """그 주의 마지막 거래일인가. 다음 거래일을 봐야 알 수 있으므로 자료의 마지막 날은 언제나 아니다."""
    weeks = [d.isocalendar()[:2] for d in dates]
    return np.array([a != b for a, b in zip(weeks[:-1], weeks[1:], strict=True)] + [False])


def targets(active: list[str], cap: float) -> dict[str, float]:
    share = min(cap, 1 / len(active)) if active else 0.0
    return {k: share for k in active} | {BASE: 1.0 - share * len(active)}


def run_portfolio(dates: list[dt.date], base: np.ndarray, sleeves: list[Sleeve], costs: Costs, cfg: dict) -> Book:
    """첫날 값이 1이고 그때는 모두 기본 자산이다."""
    by, ends = {s.key: s for s in sleeves}, week_ends(dates)
    held: dict[str, float] = {BASE: 1.0}
    book = Book(np.ones(len(dates)), [dict(held)], gains={k: np.zeros(len(dates)) for k in (*by, BASE)})
    peak: dict[str, float] = {}
    out: set[tuple[str, int]] = set()  # 낙폭 때문에 뺀 전략. 다시 심사해서 새로 통과하기 전에는 담지 않는다
    order: dict[str, float] | None = None

    def grow(k: str, t: int) -> float:
        line = base if k == BASE else by[k].values
        return float(line[t] / line[t - 1])

    for t in range(1, len(dates)):
        before = sum(held.values())
        for k in held:
            new = held[k] * grow(k, t)
            book.gains[k][t] = (new - held[k]) / before
            held[k] = new
        total = sum(held.values())
        if order is not None:
            fee = 0.0
            for k in held.keys() | order.keys():
                move = order.get(k, 0.0) * total - held.get(k, 0.0)
                market = np.array("ETF" if k == BASE else "KOSPI")
                fee += move * float(costs.buy(market)) if move > 0 else -move * float(costs.sell(dates[t], market))
            total -= fee
            book.cost += fee / before
            for k in order:
                if k not in held and k != BASE:
                    peak[k] = float(by[k].values[t])
            held = {k: w * total for k, w in order.items() if w > 0}
            order = None
        book.values[t] = total
        now = {k: v / total for k, v in held.items()}
        book.weights.append(now)
        for k in peak:
            peak[k] = max(peak[k], float(by[k].values[t]))
        if not ends[t]:
            continue
        for k in [k for k in held if k != BASE]:
            s = by[k]
            if s.span(dates[t]) is None:
                book.changes.append((dates[t], k, "review"))
            elif s.values[t] / peak[k] - 1 < cfg["exit_drawdown"] * s.worst:
                out.add((k, s.span(dates[t])))
                book.changes.append((dates[t], k, "drawdown"))
        active = [s.key for s in sleeves if (n := s.span(dates[t])) is not None and (s.key, n) not in out]
        book.changes += [(dates[t], k, "add") for k in active if k not in held]
        want = targets(active, cfg["cap"])
        same = {k for k, w in want.items() if w > 0} == held.keys()
        if not same or any(abs(want[k] - now[k]) > cfg["drift"] for k in now):
            order = want
    return book


def average(lines: list[np.ndarray]) -> np.ndarray | None:
    """여러 전략에 처음에 똑같이 나눠 넣고 그대로 둔 값. 기각된 전략 모음처럼 견줄 때 쓴다."""
    return np.mean([x / x[0] for x in lines], axis=0) if lines else None


def risk_shares(book: Book) -> dict[str, tuple[float, float]]:
    """전략마다 (더해 준 수익률의 합, 출렁임 가운데 차지한 몫)."""
    whole = sum(book.gains.values())
    spread = float(np.var(whole[1:]))
    return {k: (float(g.sum()), float(np.cov(g[1:], whole[1:], bias=True)[0, 1]) / spread if spread > 0 else 0.0)
            for k, g in book.gains.items() if np.any(g)}


def sharpe_error(sharpe: float, days: int, year: int = 252) -> float:
    """연 샤프 비율의 95% 오차 폭. Lo(2002)의 공식이며 날마다의 수익이 서로 독립이라고 본다."""
    daily = sharpe / np.sqrt(year)
    return float(1.96 * np.sqrt((1 + daily**2 / 2) / days) * np.sqrt(year))
