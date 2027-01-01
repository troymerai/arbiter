"""시세 표를 날짜 x 종목 행렬로 바꾸고, 종목군과 지표를 계산한다. 이 폴더는 LLM을 모른다."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from functools import cached_property

import numpy as np
import polars as pl

from arbiter.contracts import Condition, Factor, Universe
from arbiter.engine import oscillators as osc
from arbiter.market.store import Market
from arbiter.settings import load_config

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
        elif universe.kind == "kr_sector_etf":
            out[year] = _one_per_sector(today).head(universe.count)["code"].to_list()
            continue
        else:  # 보통주만: 우선주는 끝자리가 0이 아니고, 스팩은 이름에 드러난다
            ok = (pl.col("market").is_in(["KOSPI", "KOSDAQ"]) & pl.col("code").str.ends_with("0")
                  & ~pl.col("name").str.contains("스팩"))
        out[year] = today.filter(ok).sort(["mcap", "code"], descending=[True, False]).head(universe.count)[
            "code"].to_list()
    return out


def _one_per_sector(etfs: pl.DataFrame) -> pl.DataFrame:
    """이름으로 업종을 가려, 업종마다 시가총액이 가장 큰 ETF 하나만 남긴다."""
    cfg = load_config("etf_sectors.yaml")
    sector = pl.coalesce(*[pl.when(pl.col("name").str.contains(words)).then(pl.lit(name))
                           for name, words in cfg["sectors"].items()])
    return (etfs.filter((pl.col("market") == "ETF") & ~pl.col("name").str.contains(cfg["not"]))
            .with_columns(sector=sector).filter(pl.col("sector").is_not_null())
            .sort(["mcap", "code"], descending=[True, False]).unique("sector", keep="first", maintain_order=True))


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
    place: np.ndarray     # 종가가 그날 고가와 저가 사이 어디인가. 저가면 -1, 고가면 1. 움직임이 없으면 0
    turnover: np.ndarray  # 거래량 / 그날의 상장주식수
    index: np.ndarray     # 코스피 종가. 자료가 없으면 NaN
    mcap: np.ndarray      # 그날의 시가총액 (원)
    facts: dict[str, np.ndarray]  # 그날까지 나온 보고서로 계산한 재무 값. 자료가 없으면 비어 있다
    net: dict[str, np.ndarray]  # 외국인(foreign)과 기관(institution)이 그날 순매수한 금액 (원). 자료가 없으면 비어 있다
    sector: np.ndarray    # 종목마다 업종. 모르면 빈 글자

    @property
    def shape(self) -> tuple[int, int]:
        return self.close.shape

    @cached_property
    def _cache(self) -> dict:
        return {}

    def fact(self, name: str) -> np.ndarray:
        return self.facts[name] if name in self.facts else np.full(self.shape, np.nan)

    def bought(self, who: str, n: int) -> np.ndarray:
        """n일 동안 순매수한 금액을 그날 시가총액으로 나눈 값."""
        if who == "both":
            return self.bought("foreign", n) + self.bought("institution", n)
        return _roll(self.net[who], n, "mean") * n / self.mcap if who in self.net else np.full(self.shape, np.nan)

    def days_bought(self, who: str, n: int) -> np.ndarray:
        if who not in self.net:
            return np.full(self.shape, np.nan)
        day = self.net[who]
        return _roll(np.where(np.isfinite(day), (day > 0).astype(float), np.nan), n, "mean") * n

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
            case "flow_osc":
                return osc.flow_osc(p.close, p.place, p.turnover, n)
            case "fear_greed":
                return _whole_market(p, osc.fear_greed(p.index, n))
            case "breadth":
                return _whole_market(p, osc.breadth(p.close, p.volume, p.member, n))
            case "breadth_low":
                return _whole_market(p, osc.lowest_before(osc.breadth(p.close, p.volume, p.member, osc.BREADTH_DAYS), n))
            case "book_to_price":
                return p.fact("equity") / p.mcap
            case "earnings_yield":
                return p.fact("net_year") / p.mcap
            case "roe":
                equity = p.fact("equity")
                return np.where(equity > 0, p.fact("net_year") / equity, np.nan)
            case "profitability":
                return p.fact("operating_year") / p.fact("assets")
            case "earnings_growth":
                return (p.fact("operating_q") - p.fact("operating_q_before")) / p.fact("assets")
            case "foreign_buying" | "institution_buying" | "both_buying":
                return p.bought(f.kind.removesuffix("_buying"), n)
            case "foreign_days" | "institution_days":
                return np.round(p.days_bought(f.kind.removesuffix("_days"), n))
            case "supply_osc":
                return osc.supply_osc(p.bought("both", n))
            case "supply_level":
                return osc.rank_in_past(osc.supply_osc(p.bought("both", osc.SUPPLY_DAYS)), n)
            case "sector_strength":
                return osc.sector_strength(p.close / _lag(p.close, n) - 1, p.member, p.sector)
    raise ValueError(f.kind)


def _whole_market(p: Panel, line: np.ndarray) -> np.ndarray:
    """시장 전체의 값 하나를 모든 종목에 똑같이 준다."""
    return np.broadcast_to(line[:, None], p.shape)


FACTS = ("assets", "equity", "operating_year", "net_year", "operating_q", "operating_q_before")


def _facts(market: Market, dates: list[dt.date], codes: list[str]) -> dict[str, np.ndarray]:
    """날마다, 그날까지 나온 보고서 가운데 가장 최근 값. 보고서를 접수한 날에는 아직 쓰지 않는다."""
    if market.facts is None:
        return {}
    days = pl.DataFrame({"date": dates}, schema={"date": pl.Date})
    grid = days.join(pl.DataFrame({"stock": codes}), how="cross").sort("date", "stock", maintain_order=True)
    got = grid.join_asof(market.facts.sort("known", "rcept_no"), left_on="date", right_on="known", by="stock",
                         strategy="backward", check_sortedness=False).sort("date", "stock")
    got = got.select(pl.when(pl.col("date") <= pl.col("until")).then(pl.col(name)).alias(name) for name in FACTS)
    return {name: got[name].fill_null(np.nan).to_numpy().reshape(len(dates), len(codes)) for name in FACTS}


def _net(market: Market, dates: list[dt.date], codes: list[str], present: np.ndarray) -> dict[str, np.ndarray]:
    """투자자별 순매수. 거래가 없어 줄이 없는 날은 0이고, 그 종목의 자료가 시작하기 전과 끝난 뒤는 비워 둔다."""
    if market.net is None:
        return {}
    df = market.net.filter(pl.col("code").is_in(codes) & pl.col("date").is_between(dates[0], dates[-1]))
    row = np.searchsorted(np.array(dates, dtype="datetime64[D]"), df["date"].to_numpy().astype("datetime64[D]"))
    col = np.searchsorted(np.array(codes), df["code"].to_numpy().astype(str))
    has = np.zeros(present.shape, bool)
    has[row, col] = True
    open_ = np.logical_or.accumulate(has) & np.logical_or.accumulate(has[::-1])[::-1]
    out = {}
    for who in ("foreign", "institution"):
        out[who] = np.where(open_, 0.0, np.nan)
        out[who][row, col] = df[who].to_numpy()
    return out


def _sectors(market: Market, codes: list[str]) -> np.ndarray:
    known = dict(market.sectors.iter_rows()) if market.sectors is not None else {}
    return np.array([known.get(c) or "" for c in codes], dtype=object).astype(str)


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
    high, low, raw = grid("high"), grid("low"), grid("close")
    spread = np.where(high > low, high - low, np.nan)
    kospi = np.full(shape[0], np.nan)
    if market.index is not None:
        line = pl.DataFrame({"date": dates}).join(market.index, on="date", how="left", maintain_order="left")
        kospi = line["close"].cast(pl.Float64).fill_null(np.nan).to_numpy()
    return Panel(
        dates=dates, codes=codes, open=grid(pl.col("open") * pl.col("factor")), close=close,
        volume=grid(pl.col("volume") / pl.col("factor")), value=grid("value"), present=present,
        tradable=present & ~halted, limit_up=gap_open >= LIMIT, limit_down=gap_open <= -LIMIT,
        last_seen=seen, member=member & present, market=grid("market", "", "U6"),
        place=np.nan_to_num((2 * raw - high - low) / spread), index=kospi, mcap=grid("mcap"),
        facts=_facts(market, dates, codes), net=_net(market, dates, codes, present), sector=_sectors(market, codes),
        turnover=np.nan_to_num(grid(pl.col("volume") / pl.col("shares"))),
    )
