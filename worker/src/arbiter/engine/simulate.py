"""하루 단위 체결 모의실험.

- 신호는 그날 종가까지의 자료로 내고, 체결은 다음 거래일 시가로 한다.
- 거래정지 종목은 사지도 팔지도 못한다. 상한가로 시작하면 못 사고, 하한가로 시작하면 못 판다.
  못 산 주문은 버리고, 못 판 주문은 팔릴 때까지 다음 날로 넘긴다.
- 상장폐지되면 마지막 종가로 정리한 것으로 본다. 거래정지인 채로 폐지된 수는 따로 센다.
- 남는 현금에는 이자를 주지 않는다. 주식 수는 소수점까지 허용한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from arbiter.contracts import EventRule, RankRule
from arbiter.engine.costs import Costs
from arbiter.engine.panel import Panel


@dataclass
class Trade:
    code: str
    bought: int
    sold: int
    buy_price: float
    sell_price: float
    reason: str


@dataclass
class Run:
    equity: np.ndarray               # first - 1 날의 값 1.0부터
    first: int                       # 첫 체결일의 번호
    trades: list[Trade] = field(default_factory=list)
    traded_value: float = 0.0        # 사고판 금액 / 그날 자산의 합
    cost: float = 0.0                # 낸 비용 / 그날 자산의 합
    positions: list[int] = field(default_factory=list)
    skipped_halted: int = 0
    skipped_limit: int = 0
    delisted: int = 0
    delisted_halted: int = 0
    gain: np.ndarray = field(default_factory=lambda: np.zeros(0))  # 종목마다 벌어 준 돈. 처음 자산이 1
    shares: np.ndarray = field(default_factory=lambda: np.zeros(0))  # 마지막 날 들고 있는 주식 수
    joining: list[int] = field(default_factory=list)  # 마지막 날 종가까지 보고 새로 담기로 한 종목
    leaving: list[int] = field(default_factory=list)  # 팔기로 한 종목
    firm: bool = True                # 위의 두 신호가 확정됐나. 월말이나 주말 전의 순위는 아직 바뀔 수 있다


class _Book:
    def __init__(self, panel: Panel, costs: Costs, first: int, last: int, delist_recovery: float):
        self.recovery = delist_recovery
        n = panel.shape[1]
        self.p, self.costs = panel, costs
        self.cash, self.shares = 1.0, np.zeros(n)
        self.entry_day, self.entry_price = np.full(n, -1), np.full(n, np.nan)
        self.run = Run(np.ones(last - first + 2), first, gain=np.zeros(n))

    def mark(self, t: int) -> np.ndarray:
        """시가로 본 보유 금액. 거래가 없으면 직전 종가."""
        price = np.where(self.p.tradable[t], self.p.open[t], self.p.close[t - 1])
        return self.shares * np.nan_to_num(price)

    def settle_delisted(self, t: int, equity: float) -> None:
        gone = np.flatnonzero((self.shares > 0) & (self.p.last_seen < t))
        for i in gone:
            end = self.p.last_seen[i]
            self.run.delisted += 1
            self.run.delisted_halted += int(not self.p.tradable[end, i])
            self._sell(t, i, self.shares[i], self.p.close[end, i] * self.recovery, self.p.market[end, i], equity,
                       "delisted")

    def _sell(self, t: int, i: int, qty: float, price: float, market: str, equity: float, reason: str) -> None:
        amount = qty * price
        fee = amount * float(self.costs.sell(self.p.dates[t], np.array(market)))
        self.cash += amount - fee
        self.run.gain[i] += amount - fee
        self.shares[i] -= qty
        self.run.cost += fee / equity
        self.run.traded_value += amount / equity
        if self.shares[i] <= 1e-12:
            self.run.trades.append(Trade(self.p.codes[i], int(self.entry_day[i]), t, float(self.entry_price[i]),
                                         float(price), reason))
            self.shares[i], self.entry_day[i], self.entry_price[i] = 0.0, -1, np.nan

    def sell(self, t: int, i: int, equity: float, reason: str, qty: float | None = None) -> bool:
        if not self.p.tradable[t, i]:
            self.run.skipped_halted += 1
            return False
        if self.p.limit_down[t, i]:
            self.run.skipped_limit += 1
            return False
        self._sell(t, i, self.shares[i] if qty is None else qty, self.p.open[t, i], self.p.market[t, i], equity,
                   reason)
        return True

    def buy(self, t: int, i: int, amount: float, equity: float) -> bool:
        """amount는 비용을 뺀 주식 금액. 현금이 모자라면 남은 만큼만 산다."""
        if not self.p.tradable[t, i]:
            self.run.skipped_halted += 1
            return False
        if self.p.limit_up[t, i]:
            self.run.skipped_limit += 1
            return False
        rate = float(self.costs.buy(np.array(self.p.market[t, i])))
        amount = min(amount, self.cash / (1 + rate))
        if amount <= 1e-9:
            return False
        price = self.p.open[t, i]
        if self.shares[i] == 0:
            self.entry_day[i], self.entry_price[i] = t, price
        self.shares[i] += amount / price
        self.cash -= amount * (1 + rate)
        self.run.gain[i] -= amount * (1 + rate)
        self.run.cost += amount * rate / equity
        self.run.traded_value += amount / equity
        return True

    def close_day(self, t: int) -> float:
        value = self.cash + float(np.nansum(self.shares * np.nan_to_num(self.p.close[t])))
        self.run.equity[t - self.run.first + 1] = value
        self.run.positions.append(int((self.shares > 0).sum()))
        return value

    def finish(self, last: int) -> Run:
        """끝까지 들고 있던 종목은 마지막 종가로 친다."""
        self.run.gain += self.shares * np.nan_to_num(self.p.close[last])
        self.run.shares = self.shares.copy()
        return self.run


def simulate_event(p: Panel, rule: EventRule, costs: Costs, first: int, last: int, recovery: float = 1.0) -> Run:
    book = _Book(p, costs, first, last, recovery)
    entry = np.logical_and.reduce([p.condition(c) for c in rule.entry]) & p.member
    leave = np.logical_and.reduce([p.condition(c) for c in rule.exit]) if rule.exit else np.zeros(p.shape, bool)
    priority = np.nan_to_num(p.factor(rule.priority), nan=-np.inf)
    selling: dict[int, str] = {}
    buying: list[int] = []
    equity = 1.0

    def signals(t: int) -> None:
        """t일 종가까지 보고 다음 날 주문을 정한다."""
        nonlocal buying
        held = book.shares > 0
        for i in np.flatnonzero(held):
            if i in selling:
                continue
            change = p.close[t, i] / book.entry_price[i] - 1
            if rule.hold_days and t + 1 - book.entry_day[i] >= rule.hold_days:
                selling[i] = "hold_days"
            elif leave[t, i]:
                selling[i] = "exit_condition"
            elif rule.stop_loss and change <= -rule.stop_loss:
                selling[i] = "stop_loss"
            elif rule.take_profit and change >= rule.take_profit:
                selling[i] = "take_profit"
        room = rule.max_positions - int(held.sum()) + len(selling)
        want = np.flatnonzero(entry[t] & ~held)
        buying = want[np.argsort(-priority[t, want], kind="stable")][:max(room, 0)].tolist()

    signals(first - 1)
    for t in range(first, last + 1):
        book.settle_delisted(t, equity)
        selling = {i: r for i, r in selling.items() if book.shares[i] > 0}
        for i in list(selling):
            if book.sell(t, i, equity, selling[i]):
                del selling[i]
        for i in buying:
            if int((book.shares > 0).sum()) >= rule.max_positions:
                break
            book.buy(t, i, equity / rule.max_positions, equity)
        equity = book.close_day(t)
        signals(t)
    book.run.joining, book.run.leaving = list(buying), sorted(selling)
    return book.finish(last)


def _rebalance_days(p: Panel, how: str) -> np.ndarray:
    """주기의 마지막 거래일. 다음 거래일이 새 달(주)이면 오늘 종가로 순위를 매긴다."""
    key = [(d.year, d.month) if how == "monthly" else d.isocalendar()[:2] for d in p.dates]
    return np.array([a != b for a, b in zip(key[:-1], key[1:], strict=True)] + [False])


def simulate_rank(p: Panel, rule: RankRule | None, costs: Costs, first: int, last: int,
                  recovery: float = 1.0) -> Run:
    """rule이 None이면 종목군 전체를 매달 같은 비중으로 담는 비교 기준이다."""
    book = _Book(p, costs, first, last, recovery)
    days = _rebalance_days(p, rule.rebalance if rule else "monthly")
    days[first - 1] = True  # 구간의 첫날은 바로 담는다
    allowed = p.member.copy()
    score = None
    if rule:
        for c in rule.filters:
            allowed &= p.condition(c)
        score = p.factor(rule.by) * (1 if rule.order == "low" else -1)

    def pick(t: int) -> np.ndarray:
        names = np.flatnonzero(allowed[t] & np.isfinite(p.close[t]))
        if score is None:
            return names
        names = names[np.isfinite(score[t, names])]
        return names[np.argsort(score[t, names], kind="stable")][: rule.top_n]

    target: np.ndarray | None = pick(first - 1)
    leaving: set[int] = set()
    equity = 1.0
    for t in range(first, last + 1):
        book.settle_delisted(t, equity)
        if target is not None:
            now = book.mark(t)
            total = book.cash + float(now.sum())
            weight = 1.0 / (rule.top_n if rule else max(len(target), 1))
            goal = np.zeros(p.shape[1])
            goal[target] = total * weight
            leaving = set()
            for i in np.flatnonzero(book.shares > 0):
                if goal[i] == 0:
                    if not book.sell(t, i, equity, "rebalance"):
                        leaving.add(i)
                elif now[i] > goal[i] and p.tradable[t, i]:
                    book.sell(t, i, equity, "trim", qty=(now[i] - goal[i]) / p.open[t, i])
            for i in target:
                if goal[i] > now[i]:
                    book.buy(t, i, goal[i] - now[i], equity)
        else:
            for i in list(leaving):
                if book.shares[i] == 0 or book.sell(t, i, equity, "rebalance"):
                    leaving.discard(i)
        equity = book.close_day(t)
        target = pick(t) if days[t] else None
    held, now = set(np.flatnonzero(book.shares > 0).tolist()), pick(last).tolist()
    book.run.joining, book.run.leaving = [i for i in now if i not in held], sorted(held - set(now))
    book.run.firm = bool(days[last])
    return book.finish(last)


def simulate(p: Panel, rule: EventRule | RankRule | None, costs: Costs, first: int, last: int,
             delist_recovery: float = 1.0) -> Run:
    """delist_recovery: 상장폐지 때 마지막 종가의 몇 배를 돌려받나. 기본은 1, 검사에서는 0으로도 본다."""
    if isinstance(rule, EventRule):
        return simulate_event(p, rule, costs, first, last, delist_recovery)
    return simulate_rank(p, rule, costs, first, last, delist_recovery)
