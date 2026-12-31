"""성과 지표. 판결 보고서와 포트폴리오 화면이 같은 코드를 쓴다."""

from __future__ import annotations

import datetime as dt
import math
from statistics import NormalDist

import numpy as np

from arbiter.contracts import Metrics

YEAR = 252
EULER = 0.5772156649015329
_N = NormalDist()


def daily_returns(equity: np.ndarray) -> np.ndarray:
    return equity[1:] / equity[:-1] - 1


def max_drawdown(equity: np.ndarray) -> float:
    return float((equity / np.maximum.accumulate(equity) - 1).min())


def cagr(equity: np.ndarray, start: dt.date, end: dt.date) -> float:
    years = max((end - start).days, 1) / 365.25
    return float((equity[-1] / equity[0]) ** (1 / years) - 1) if equity[-1] > 0 else -1.0


def compute(equity: np.ndarray, riskfree: np.ndarray, start: dt.date, end: dt.date) -> Metrics:
    """riskfree는 날마다의 연 금리. equity보다 하나 짧다."""
    r = daily_returns(equity)
    extra = r - riskfree / YEAR
    sd = float(extra.std(ddof=1)) if len(extra) > 1 else 0.0
    down = math.sqrt(float(np.mean(np.minimum(extra, 0) ** 2)))
    return Metrics(
        cagr=cagr(equity, start, end), volatility=float(r.std(ddof=1)) * math.sqrt(YEAR) if len(r) > 1 else 0.0,
        max_drawdown=max_drawdown(equity),
        sharpe=float(extra.mean()) / sd * math.sqrt(YEAR) if sd > 1e-12 else None,
        sortino=float(extra.mean()) / down * math.sqrt(YEAR) if down > 1e-12 else None,
        total_return=float(equity[-1] / equity[0] - 1),
    )


def expected_max_sharpe(trials: int, days: int) -> float:
    """실력이 없는 전략을 trials번 시험했을 때 1등의 하루 샤프 비율 기댓값. 한 번이면 0."""
    if trials < 2:
        return 0.0
    spread = math.sqrt(1 / (days - 1))
    return spread * ((1 - EULER) * _N.inv_cdf(1 - 1 / trials) + EULER * _N.inv_cdf(1 - 1 / (trials * math.e)))


def deflated_sharpe(extra: np.ndarray, trials: int) -> float:
    """Bailey, Lopez de Prado의 Deflated Sharpe Ratio. 시도 횟수를 감안해도 샤프가 0보다 클 확률."""
    days = len(extra)
    sd = extra.std(ddof=1)
    if days < 3 or sd < 1e-12:
        return 0.0
    sr = float(extra.mean() / sd)
    z = (extra - extra.mean()) / extra.std(ddof=0)
    skew, kurt = float((z**3).mean()), float((z**4).mean())
    spread = math.sqrt(max(1 - skew * sr + (kurt - 1) / 4 * sr**2, 1e-12))
    return _N.cdf((sr - expected_max_sharpe(trials, days)) * math.sqrt(days - 1) / spread)


def yearly_returns(equity: np.ndarray, dates: list[dt.date]) -> dict[str, float]:
    """dates는 equity[1:]의 날짜."""
    out: dict[str, float] = {}
    prev = 0
    for i, day in enumerate(dates, 1):
        if i == len(dates) or dates[i].year != day.year:
            out[str(day.year)] = float(equity[i] / equity[prev] - 1)
            prev = i
    return out
