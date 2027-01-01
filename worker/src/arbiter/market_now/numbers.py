"""시장 상태 탭의 계산. 모두 그날까지의 자료로만 계산하므로 지난 날의 값이 나중에 바뀌지 않는다."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

from arbiter.engine import oscillators as osc

YEAR = 252
STATES = [f"{a}·{b}" for a in ("상승", "하락") for b in ("안정", "불안")]


def _hold(raw: list[bool | None], days: int) -> list[bool | None]:
    """다른 값이 days일 이어질 때에만 바꾼다."""
    out, now, run = [], None, 0
    for x in raw:
        if x is not None:
            now = x if now is None else now
            run = run + 1 if x != now else 0
            if run >= days:
                now, run = x, 0
        out.append(now)
    return out


def regime(close: np.ndarray, cfg: dict) -> pl.DataFrame:
    """날마다 평균, 변동성, 지금까지 변동성의 가운데 값, 국면. 자료가 모자란 앞부분은 비운다."""
    n, moves = cfg["vol_days"], np.diff(np.log(close), prepend=np.nan)
    average = osc.moving_mean(close, cfg["trend_days"])
    vol = np.array([moves[i - n + 1: i + 1].std(ddof=1) * YEAR**0.5 if i >= n else np.nan for i in range(len(close))])
    usual = np.array([np.median(vol[n:i]) if i >= n + cfg["vol_history"] else np.nan for i in range(len(close))])
    above = _hold([None if np.isnan(m) else bool(c > m) for c, m in zip(close, average, strict=True)], cfg["hold_days"])
    rough = _hold([None if np.isnan(m) else bool(v > m) for v, m in zip(vol, usual, strict=True)], cfg["hold_days"])
    names = [None if a is None or b is None else f"{'상승' if a else '하락'}·{'불안' if b else '안정'}"
             for a, b in zip(above, rough, strict=True)]
    return pl.DataFrame({"average": average, "vol": vol, "usual": usual, "state": names},
                        schema_overrides={"state": pl.String})


def spread(stocks: pl.DataFrame) -> pl.DataFrame:
    """시장과 날마다 오르고 내린 종목, 신고가와 신저가, 200일 평균 위에 있는 종목. 우선주와 스팩은 뺀다."""
    step = pl.when(pl.col("base") > 0).then(pl.col("close") / pl.col("base")).otherwise(1.0)
    line, traded = pl.col("line"), ~pl.col("halted")
    table = (
        stocks.filter(pl.col("market").is_in(["KOSPI", "KOSDAQ"]) & pl.col("code").str.ends_with("0")
                      & ~pl.col("name").str.contains("스팩"))
        .sort("code", "date").with_columns(line=step.cum_prod().over("code"), step=step)
        .with_columns(top=line.rolling_max(YEAR).over("code"), bottom=line.rolling_min(YEAR).over("code"),
                      average=line.rolling_mean(200).over("code"), month=(line / line.shift(20) - 1).over("code")))
    up, down = traded & (pl.col("step") > 1), traded & (pl.col("step") < 1)
    return table.group_by("market", "date").agg(
        up=up.sum(), down=down.sum(), flat=(traded & (pl.col("step") == 1)).sum(),
        up_value=pl.col("value").filter(up).sum(), down_value=pl.col("value").filter(down).sum(),
        top=(traded & (line >= pl.col("top"))).sum(), bottom=(traded & (line <= pl.col("bottom"))).sum(),
        above=(line > pl.col("average")).mean(), month=pl.col("month").median(), count=pl.len()).sort("market", "date")


def mood(kospi: pl.DataFrame, wide: pl.DataFrame, gauges: pl.DataFrame, cfg: dict) -> pl.DataFrame:
    """날마다 여섯 항목의 점수(0~100)와 그 평균. 점수는 오늘을 포함한 지난 1년 가운데 어느 자리인지다.

    wide는 spread()의 코스피 줄. 모든 항목이 있는 날에만 평균을 낸다.
    """
    n, smooth = cfg["look_days"], cfg["smooth_days"]
    days = kospi.join(wide, on="date", how="left").sort("date")
    for name in gauges["name"].unique().sort().to_list():  # 쉬는 날이 달라 하루씩 어긋난 날은 바로 앞의 값을 쓴다
        one = gauges.filter(pl.col("name") == name).sort("date").select("date", pl.col("value").alias(name))
        days = days.join_asof(one, on="date", strategy="backward", tolerance="7d")
    get = lambda name: days[name].cast(pl.Float64).to_numpy().copy()  # noqa: E731
    past = lambda a: np.concatenate([np.full(20, np.nan), a[20:] / a[:-20] - 1])  # noqa: E731
    close, traded = get("close"), get("up_value") + get("down_value")
    raw = {
        "trend": close / osc.moving_mean(close, cfg["trend_days"]) - 1,
        "peaks": osc.moving_mean((get("top") - get("bottom")) / get("count"), smooth),
        "volume": osc.moving_mean((get("up_value") - get("down_value")) / np.where(traded > 0, traded, np.nan), smooth),
        "calm": -get("volatility"),
        "shelter": past(close) - past(get("bond")),
        "credit": get("safe_rate") - get("risky_rate"),
    }
    scores = {k: osc.rank_in_past(v, n) for k, v in raw.items()}
    score = np.mean(list(scores.values()), axis=0)  # 하나라도 비면 비운다
    return pl.DataFrame({"date": days["date"], "score": score, **scores, **{f"{k}_raw": v for k, v in raw.items()}})


def since(states: list, dates: list[dt.date]) -> tuple[dt.date, int]:
    """마지막 상태가 시작된 날과 그 뒤로 이어진 거래일 수."""
    i = len(states) - 1
    while i and states[i - 1] == states[-1]:
        i -= 1
    return dates[i], len(states) - i


def by_state(equity: list, states: dict[dt.date, str | None]) -> dict[str, tuple[float, int]]:
    """국면마다 비교 기준보다 한 해에 얼마나 더 벌었나. 그날 수익은 전날 저녁에 알 수 있던 국면으로 나눈다."""
    gain: dict[str, list[float]] = {}
    for (before, a0, b0), (_, a1, b1) in zip(equity, equity[1:], strict=False):
        if (state := states.get(before)) is not None:
            gain.setdefault(state, []).append(float(np.log(a1 / a0) - np.log(b1 / b0)))
    return {k: (float(np.exp(np.mean(v) * YEAR) - 1), len(v)) for k, v in gain.items()}


def change(close: np.ndarray, days: int) -> float:
    return float(close[-1] / close[-1 - days] - 1)


def flow_trend(net: np.ndarray, mcap: np.ndarray) -> tuple[bool, int] | None:
    """외국인과 기관의 5일 순매수를 시가총액으로 나눈 흐름이 세지는 중인가와, 그렇게 된 지 며칠째인가."""
    share = osc.moving_mean(net, osc.SUPPLY_DAYS) * osc.SUPPLY_DAYS / mcap
    line = osc.supply_osc(share)
    if not np.isfinite(line[-1]):
        return None
    signs = list(line > 0)
    return bool(signs[-1]), since(signs, signs)[1]


def streak(net: np.ndarray) -> int:
    """며칠째 사고 있으면 양수, 팔고 있으면 음수."""
    n, sign = 0, np.sign(net[-1])
    while sign and n < len(net) and np.sign(net[-1 - n]) == sign:
        n += 1
    return int(n * sign)
