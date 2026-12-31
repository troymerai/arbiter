"""시세 표를 날짜 x 종목 행렬로 바꾸고, 종목군과 지표를 계산한다. 이 폴더는 LLM을 모른다."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from functools import cached_property

import numpy as np
import polars as pl

from arbiter.contracts import Condition, Factor, Universe
from arbiter.market.store import Market

LIMIT = 0.29  # 가격제한폭 30%에서 호가 단위로 깎이는 몫을 뺀 값


def universe_by_year(prices: pl.DataFrame, universe: Universe) -> dict[int, list[str]]:
    """매년 첫 거래일의 종목군. 그 전 거래일의 시가총액으로 고른다. 자료의 첫해만 첫날 값을 쓴다."""
    days = prices["date"].unique().sort()
    out: dict[int, list[str]] = {}
    for year in sorted(set(days.dt.year().to_list())):
        first = days.filter(days.dt.year() == year)[0]
        before = days.filter(days < first)
        pick = before[-1] if len(before) else first
        today = prices.filter((pl.col("date") == pick) & ~pl.col("halted") & pl.col("mcap").is_not_null())
        if universe.kind == "kr_etf":
            ok = (pl.col("market") == "ETF") & ~pl.col("name").str.contains("레버리지|인버스|2X|선물")
        else:  # 보통주만: 우선주는 끝자리가 0이 아니고, 스팩은 이름에 드러난다
            ok = (pl.col("market").is_in(["KOSPI", "KOSDAQ"]) & pl.col("code").str.ends_with("0")
                  & ~pl.col("name").str.contains("스팩"))
        out[year] = today.filter(ok).sort(["mcap", "code"], descending=[True, False]).head(universe.count)[
            "code"].to_list()
    return out


@dataclass(frozen=True)
class Panel:
    dates: list[dt.date]
    codes: list[str]
    open: np.ndarray      # 수정 시가. 거래가 없으면 NaN
    close: np.ndarray     # 수정 종가. 거래정지 중에는 직전 값, 상장 전은 NaN
    volume: np.ndarray    # 수정 거래량
    value: np.ndarray     # 거래대금 (원)
    present: np.ndarray   # 그날 시세에 이름이 있었나
    tradable: np.ndarray  # 거래가 있었나
    limit_up: np.ndarray  # 상한가로 시작했나
    limit_down: np.ndarray
    last_seen: np.ndarray  # 마지막으로 나온 날의 번호. 자료 끝보다 이르면 상장폐지
    member: np.ndarray    # 그날 종목군에 들어 있나
    market: np.ndarray    # KOSPI, KOSDAQ, ETF (날짜별)

    @property
    def shape(self) -> tuple[int, int]:
        return self.close.shape

    @cached_property
    def _cache(self) -> dict:
        return {}

    def factor(self, f: Factor) -> np.ndarray:
        if f not in self._cache:
            self._cache[f] = compute_factor(self, f)
        return self._cache[f]

    def condition(self, c: Condition) -> np.ndarray:
        left = self.factor(c.left)
        right = self.factor(c.right) if isinstance(c.right, Factor) else np.full(self.shape, float(c.right))
        valid = np.isfinite(left) & np.isfinite(right)
        with np.errstate(invalid="ignore"):
            if c.op in (">", ">=", "<", "<="):
                hit = {">": left > right, ">=": left >= right, "<": left < right, "<=": left <= right}[c.op]
                return hit & valid
            above = left > right if c.op == "cross_above" else left < right
            before = np.zeros_like(above)
            before[1:] = ~above[:-1] & valid[:-1]
            return above & before & valid


def _lag(a: np.ndarray, k: int) -> np.ndarray:
    if k == 0:
        return a
    out = np.full_like(a, np.nan)
    out[k:] = a[:-k]
    return out


def _roll(a: np.ndarray, n: int, how: str) -> np.ndarray:
    """오늘을 포함한 n일 창. 창 안에 빈 값이 있으면 NaN."""
    out = np.full_like(a, np.nan)
    if a.shape[0] < n:
        return out
    windows = np.lib.stride_tricks.sliding_window_view(a, n, axis=0)
    with np.errstate(invalid="ignore"):
        if how == "mean":
            out[n - 1:] = windows.mean(axis=-1)
        elif how == "max":
            out[n - 1:] = windows.max(axis=-1)
        elif how == "min":
            out[n - 1:] = windows.min(axis=-1)
        elif how == "std":
            out[n - 1:] = windows.std(axis=-1, ddof=1) if n > 1 else np.nan
    return out


def compute_factor(p: Panel, f: Factor) -> np.ndarray:
    n = f.n or 1
    with np.errstate(divide="ignore", invalid="ignore"):
        match f.kind:
            case "close":
                return p.close
            case "sma":
                return _roll(p.close, n, "mean")
            case "highest_close":
                return _roll(_lag(p.close, 1), n, "max")
            case "lowest_close":
                return _roll(_lag(p.close, 1), n, "min")
            case "return":
                recent = _lag(p.close, f.skip)
                return recent / _lag(recent, n) - 1
            case "volatility":
                return _roll(p.close / _lag(p.close, 1) - 1, n, "std")
            case "volume_ratio":
                base = _roll(_lag(p.volume, 1), n, "mean")
                return np.where(base > 0, p.volume / base, np.nan)
            case "trading_value":
                return _roll(p.value, n, "mean")
    raise ValueError(f.kind)


def build_panel(market: Market, universe: Universe, end: dt.date, start: dt.date | None = None) -> Panel:
    prices = market.prices.filter(pl.col("date") <= end)
    members = universe_by_year(prices, universe)
    codes = sorted({c for names in members.values() for c in names})
    if start:
        prices = prices.filter(pl.col("date") >= start)
    dates = prices["date"].unique().sort().to_list()
    df = prices.filter(pl.col("code").is_in(codes))
    row = np.searchsorted(np.array(dates, dtype="datetime64[D]"), df["date"].to_numpy().astype("datetime64[D]"))
    col = np.searchsorted(np.array(codes), df["code"].to_numpy().astype(str))
    shape = (len(dates), len(codes))

    def grid(expr: pl.Expr | str, fill=np.nan, dtype=float) -> np.ndarray:
        out = np.full(shape, fill, dtype=dtype)
        out[row, col] = df.select(expr).to_series().to_numpy()
        return out

    present = np.zeros(shape, bool)
    present[row, col] = True
    halted = grid("halted", True, bool)
    close = grid(pl.col("close") * pl.col("factor"))
    for t in range(1, shape[0]):  # 거래정지로 빠진 날은 직전 종가를 이어 쓴다
        gap = np.isnan(close[t])
        close[t, gap] = close[t - 1, gap]
    seen = np.where(present.any(axis=0), shape[0] - 1 - present[::-1].argmax(axis=0), -1)
    after = np.arange(shape[0])[:, None] > seen[None, :]
    close[after] = np.nan
    member = np.zeros(shape, bool)
    index = {c: i for i, c in enumerate(codes)}
    years = np.array([d.year for d in dates])
    for year, names in members.items():
        member[np.ix_(years == year, [index[c] for c in names])] = True
    ratio = pl.when(~pl.col("halted") & (pl.col("base") > 0)).then(pl.col("open") / pl.col("base") - 1)
    gap_open = grid(ratio.otherwise(0.0), 0.0)
    return Panel(
        dates=dates, codes=codes, open=grid(pl.col("open") * pl.col("factor")), close=close,
        volume=grid(pl.col("volume") / pl.col("factor")), value=grid("value"), present=present,
        tradable=present & ~halted, limit_up=gap_open >= LIMIT, limit_down=gap_open <= -LIMIT,
        last_seen=seen, member=member & present, market=grid("market", "", "U6"),
    )
