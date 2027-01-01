"""시장 상태 화면에 보일 글자를 만들고 저장한다. 웹은 다시 계산하거나 반올림하지 않는다."""

from __future__ import annotations

import datetime as dt
import re

import numpy as np
import polars as pl
from psycopg.types.json import Jsonb

from arbiter.contracts import Gauge, HeatMap, Mark, MarketFlows, MarketPage, PageRow, SectorTable, StateRow
from arbiter.market_now import numbers as n
from arbiter.market_now.data import Now, group_etfs, heat_stocks
from arbiter.settings import load_config

SPANS = {"1일": 1, "1주": 5, "1개월": 20}
HALF = 126
TOP = 5
ITEMS = {  # 항목, 낱낱의 값을 적는 꼴
    "trend": ("코스피 추세", "125일 평균 대비 {:+.1%}"),
    "peaks": ("신고가와 신저가", "신고가 비율에서 신저가 비율을 뺀 20일 평균 {:+.1%}p"),
    "volume": ("상승·하락 거래대금", "상승 종목과 하락 종목의 거래대금 차이 {:+.0%}"),
    "calm": ("변동성지수", "코스피 200 변동성지수 {:.1f}"),
    "shelter": ("주식과 채권", "20일 수익률 차이 {:+.1%}p"),
    "credit": ("회사채 금리 차이", "BBB-와 AA-의 차이 {:.2f}%p"),
}
METHOD = ("CNN 공포·탐욕 지수처럼 여러 항목을 같은 비중으로 평균합니다. 항목마다 최근 1년 가운데 현재 위치를 "
          "0~100점으로 환산하며, 지난 점수는 나중에 바뀌지 않습니다. "
          "CNN이 쓰는 풋·콜 비율은 제공되는 데이터가 없어 제외했습니다.")

TREND_NOTE = "수급 흐름은 외국인과 기관의 5일 순매수를 시가총액으로 나눈 값의 방향입니다."


def pct(x: float, digits: int = 1) -> str:
    text = f"{x * 100:+.{digits}f}%"
    return text if re.search("[1-9]", text) else text[1:]


def won(x: float) -> str:
    """억 원 단위. 1조가 넘으면 조로 적는다."""
    if abs(x) >= 9.995e11:
        return f"{x / 1e12:+.2f}조"
    return f"{round(x / 1e8):+,}억" if round(x / 1e8) else "0억"


def band(score: float, cfg: dict) -> str:
    return next(name for limit, name in sorted(cfg["bands"].items()) if round(score) < limit)


def _moves(close: np.ndarray, *more: int) -> list[str]:
    return [pct(n.change(close, k)) if len(close) > k else "-" for k in (*SPANS.values(), *more)]


def _index(now: Now, group: str, name: str) -> pl.DataFrame:
    table = now.indexes.filter((pl.col("group") == group) & (pl.col("name") == name)).sort("date")
    if table.is_empty() or table["date"][-1] != now.as_of:
        raise ValueError(f"{name} 지수에 {now.as_of} 값이 없습니다")
    return table


def _group(market: str, cfg: dict) -> str:
    return cfg["indexes"][market][2]


def sector_tables(now: Now, cfg: dict) -> list[SectorTable]:
    out = []
    for market, names in cfg["sectors"].items():
        closes = {name: _index(now, _group(market, cfg), name)["close"].to_numpy() for name in names.values()}
        half = {name: n.change(c, HALF) for name, c in closes.items()}
        order = sorted(half, key=lambda k: -half[k])
        out.append(SectorTable(market=market, rows=[[name, *_moves(closes[name]), pct(half[name]), str(k)]
                                                    for k, name in enumerate(order, 1)]))
    return out


def _lines(table: pl.DataFrame) -> dict[str, np.ndarray]:
    """종목마다 첫날을 1로 놓은 수정 주가."""
    step = pl.when(pl.col("base") > 0).then(pl.col("close") / pl.col("base")).otherwise(1.0)
    made = table.sort("code", "date").with_columns(line=step.cum_prod().over("code"))
    return {code: np.array(x) for code, x in made.group_by("code", maintain_order=True).agg("line").iter_rows()}


def heat_maps(now: Now, cfg: dict) -> list[HeatMap]:
    """업종마다 큰 종목. 업종 이름을 아직 받지 못한 종목은 기타로 묶는다."""
    plain = lambda name: re.sub(r"[·,\s]", "", name)  # noqa: E731
    big = heat_stocks(now.stocks, cfg["heat"]["count"])
    lines = _lines(now.stocks.filter(pl.col("code").is_in(big["code"].implode())))
    out = []
    for market, ko in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        known, sizes, found = {plain(x): x for x in cfg["sectors"][ko].values()}, {}, {}
        for code, name, mcap in big.filter(pl.col("market") == market).select("code", "name", "mcap").iter_rows():
            said = now.industries.get(code, "")
            sector = known.get(plain(said), said or "기타")
            sizes[sector] = sizes.get(sector, 0) + mcap
            found.setdefault(sector, []).append([name, won(mcap)[1:], *_moves(lines[code], HALF)])
        out.append(HeatMap(market=ko, sectors={k: found[k] for k in sorted(found, key=lambda k: -sizes[k])}))
    return out


def gauge(title: str, text: str, table: pl.DataFrame, digits: int = 2) -> Gauge | None:
    """해마다 약 252번 나오는 지표 하나."""
    rows = table.sort("date").select("date", "value").rows()
    if len(rows) < 2:
        return None
    say = lambda x, sign="": f"{round(x, digits) + 0.0:{sign}.{digits}f}"  # noqa: E731
    (_, last), (_, earlier) = rows[-1], rows[-2]
    return Gauge(title=title, text=text, as_of=rows[-1][0], value=say(last), change=say(last - earlier, "+"),
                 before=[[ko, say(rows[-1 - k][1])] for ko, k in (("1주 전", 5), ("1개월 전", 20), ("1년 전", n.YEAR))
                         if len(rows) > k], line=rows[-n.YEAR - 1:])


STRESS = ("금융 스트레스 지수",
          "미국 금융조사국이 신용, 주식, 변동성 등 33개 지표로 계산합니다. 0보다 높으면 평소보다 불안합니다.")


def breadth_text(index: float, usual: float) -> str:
    gap = index - usual
    head = f"최근 1개월 코스피 {pct(index)}, 코스피 종목의 중앙값 {pct(usual)}"
    if abs(gap) < 0.02:
        return head + ". 지수와 개별 종목이 비슷하게 움직였습니다."
    return head + (". 일부 대형주가 지수를 끌어올렸습니다." if gap > 0 and index > 0 else
                   ". 대형주가 개별 종목보다 덜 내렸습니다." if gap > 0 else
                   ". 지수보다 많은 종목이 더 올랐습니다." if usual > 0 else ". 대형주가 지수를 끌어내렸습니다.")


def etf_rows(now: Now, cfg: dict) -> tuple[list[list[str]], list[PageRow]]:
    """묶음마다 시가총액이 가장 큰 ETF 하나와, 1개월 수익률과 거래대금 순위."""
    etf = cfg["etf"]
    lines = _lines(now.etfs)
    today = now.etfs.filter(pl.col("date") == now.as_of)
    rows = [[code, group, name, *_moves(lines[code])] for code, group, name in group_etfs(now.etfs, etf)]
    big = today.filter((pl.col("mcap") >= etf["rank_mcap"]) & ~pl.col("name").str.contains(etf["not"]))
    month = sorted(((n.change(lines[c], 20), name) for c, name in big.select("code", "name").iter_rows()
                    if len(lines[c]) > 20), reverse=True)
    busy = today.sort(["value", "code"], descending=[True, False]).head(TOP)
    row = lambda title, text, mark: PageRow(title=title, state="none", mark=mark, text=text)  # noqa: E731
    return rows, [*(row("1개월 상승률", name, pct(x)) for x, name in month[:TOP]),
                  *(row("1개월 하락률", name, pct(x)) for x, name in month[::-1][:TOP]),
                  *(row("거래대금", name, won(v)[1:]) for name, v in busy.select("name", "value").iter_rows())]


def strategy_rows(conn, kospi: pl.DataFrame, states: list, current: str) -> tuple[list[str], list[int], list[StateRow], str]:
    """ARBITER가 낸 전략의 마지막 판결 보고서에 있는 2025년까지의 성과를 국면으로 나눈다."""
    by_day = dict(zip(kospi["date"], states, strict=True))
    names = [current, *(s for s in n.STATES if s != current)]
    found, counts, period = [], dict.fromkeys(names, 0), ""
    for sid, name, verdict, equity in conn.execute(STRATEGIES).fetchall():
        line = [(dt.date.fromisoformat(d), a, b) for d, a, b in equity if d < "2026-01-01"]
        got = n.by_state(line, by_day)
        counts = {s: max(counts[s], got.get(s, (0, 0))[1]) for s in names}
        period = f"{line[1][0].year}~{line[-1][0].year}년"
        found.append((got.get(current, (-9.0, 0))[0], StateRow(strategy_id=sid, name=name, verdict=verdict, cells=[
            pct(got[s][0]) if s in got else "-" for s in names])))
    found.sort(key=lambda x: -x[0])
    return names, [counts[s] for s in names], [row for _, row in found], period


STRATEGIES = """
SELECT s.id, s.name, l.verdict, l.page -> 'equity' FROM strategies s JOIN LATERAL (
    SELECT verdict, page FROM verdict_ledger v WHERE v.strategy_id = s.id AND v.page ? 'equity' ORDER BY v.id DESC LIMIT 1
) l ON true WHERE s.shared AND jsonb_array_length(l.page -> 'equity') > 250 ORDER BY s.id"""


def build(now: Now, conn) -> MarketPage:
    cfg = load_config("market_now.yaml")
    rule, tone = cfg["regime"], cfg["mood"]
    days, close = now.kospi["date"].to_list(), now.kospi["close"].to_numpy()
    if days[-1] != now.as_of:
        raise ValueError(f"코스피에 {now.as_of} 값이 없습니다")
    state = n.regime(close, rule)
    states, last = state["state"].to_list(), state.row(-1, named=True)
    began, lasted = n.since(states, days)
    wide = n.spread(now.stocks)
    kospi = wide.filter(pl.col("market") == "KOSPI")
    mood = n.mood(now.kospi, kospi, now.gauges, tone).filter(pl.col("score").is_finite())
    if mood.is_empty() or mood["date"][-1] != now.as_of:
        raise ValueError(f"공포·탐욕 지수에 {now.as_of} 값이 없습니다")
    score = mood["score"].to_numpy()
    smooth = [float(np.mean(score[max(0, i - 19): i + 1])) for i in range(len(score))]
    mark = lambda title, x: Mark(title=title, score=round(x), text=band(x, tone))  # noqa: E731
    at = mood.row(-1, named=True)
    shown = {k: abs(at[f"{k}_raw"]) if k in ("calm", "credit") else at[f"{k}_raw"] for k in ITEMS}  # 뒤집어 둔 두 항목
    items = [Mark(title=title, score=round(at[k]), text=text.format(shown[k])) for k, (title, text) in ITEMS.items()]
    before, today = (kospi.row(i, named=True) for i in (-2, -1))
    share = lambda r: r["up"] / max(1, r["up"] + r["down"] + r["flat"])  # noqa: E731
    changes = []
    if states[-1] != states[-2]:
        changes.append(f"시장 국면이 {states[-2]}에서 {toward(states[-1])} 바뀌었습니다.")
    a, b = round(score[-2]), round(score[-1])
    changes += [f"공포·탐욕 지수는 {a}에서 {toward(b)} {'올랐습니다' if b > a else '내렸습니다'}." if a != b else
                f"공포·탐욕 지수는 {toward(b)} 전 거래일과 같습니다.",
                f"코스피 상승 종목 비율은 {share(before):.0%}에서 {share(today):.0%}로 "
                + ("늘었습니다." if share(today) >= share(before) else "줄었습니다.")]
    index_rows, year = [], now.as_of.year
    for name, (_, _, group, title) in cfg["indexes"].items():
        table = _index(now, group, title)
        c = table["close"].to_numpy()
        base = table.filter(pl.col("date").dt.year() < year)["close"]
        index_rows.append([name, f"{c[-1]:,.2f}", *_moves(c), pct(c[-1] / base[-1] - 1) if len(base) else "-"])
    rows = [[ko, *(f"{r[k]:,}" for k in ("up", "flat", "down", "top", "bottom")), f"{r['above']:.0%}"]
            for m, ko in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")) for r in wide.filter(
                (pl.col("market") == m) & (pl.col("date") == now.as_of)).iter_rows(named=True)]
    etfs, ranks = etf_rows(now, cfg)
    names, counts, strategies, period = strategy_rows(conn, now.kospi, states, states[-1])
    show = slice(-tone["look_days"] - 1, None)
    return MarketPage(
        as_of=now.as_of, changes=changes, state=states[-1], state_since=began, state_days=lasted,
        state_reasons=[
            f"코스피 {close[-1]:,.2f}, {rule['trend_days']}일 평균 {last['average']:,.2f}보다 "
            f"{abs(close[-1] / last['average'] - 1):.1%} {'높음' if close[-1] > last['average'] else '낮음'}",
            f"{rule['vol_days']}일 변동성 연 {last['vol']:.1%}, 2020년 이후 중앙값 {last['usual']:.1%}보다 "
            f"{'높음' if last['vol'] > last['usual'] else '낮음'}"],
        state_rule=f"코스피가 {rule['trend_days']}일 평균보다 높으면 상승, 변동성이 중앙값보다 높으면 불안으로 봅니다. "
                   f"{rule['hold_days']}거래일 연속 달라져야 국면을 변경합니다.",
        trend=[(d, round(float(c), 2), round(float(m), 2))
               for d, c, m in zip(days, close, state["average"], strict=True)][show],
        mood=mark("공포·탐욕 지수", score[-1]),
        mood_before=[mark(title, score[-1 - k]) for title, k in (
            ("1주 전", 5), ("1개월 전", 20), ("1년 전", tone["look_days"])) if len(score) > k],
        mood_items=items, mood_method=METHOD,
        mood_line=[(d, round(float(x), 1), round(y, 1)) for d, x, y in zip(mood["date"], score, smooth, strict=True)][show],
        indexes=index_rows, breadth=rows, breadth_text=breadth_text(n.change(close, 20), today["month"]),
        sectors=sector_tables(now, cfg), heat=heat_maps(now, cfg),
        abroad=[x for x in [gauge(*STRESS, now.abroad.filter(pl.col("name") == "stress"))] if x], etfs=etfs, etf_ranks=ranks,
        states=names, state_counts=counts, strategies=strategies, strategies_period=period)


def toward(word: str | int) -> str:
    """숫자나 국면 뒤에 '로'나 '으로'를 붙인다. 안정과 불안, 0과 3과 6으로 끝나면 '으로'다."""
    return f"{word}{'으로' if str(word)[-1] in '036정안' else '로'}"


def _sums(table: pl.DataFrame, days: int) -> list[str]:
    last = table.sort("date").tail(days)
    return [won(last[who].sum()) for who in ("foreign", "institution", "person")]


def _trend(table: pl.DataFrame, index: pl.DataFrame) -> str:
    joined = table.sort("date").join(index.select("date", "mcap"), on="date", how="inner", maintain_order="left")
    found = n.flow_trend((joined["foreign"] + joined["institution"]).to_numpy(), joined["mcap"].to_numpy())
    return "-" if found is None else f"{'개선' if found[0] else '둔화'} {found[1]}일째"


def build_flows(now: Now, page: MarketPage) -> MarketFlows | None:
    """수급이 그날까지 오지 않았으면 싣지 않는다."""
    cfg = load_config("market_now.yaml")
    by_code = {code: now.index_flows.filter(pl.col("code") == code).sort("date")
               for code in now.index_flows["code"].unique().to_list()}
    codes = {name: code for name, (code, *_) in cfg["indexes"].items()}
    if any(c not in by_code or by_code[c]["date"][-1] != now.as_of for c in codes.values()):
        return None
    kospi = by_code[codes["코스피"]]
    changes = []
    for who, ko in (("foreign", "외국인이"), ("institution", "기관이")):
        if k := n.streak(kospi[who].to_numpy()):
            total, many = won(kospi[who].tail(abs(k)).sum()).lstrip("+-"), abs(k) > 1
            days, side = f"{abs(k)}거래일 연속 " if many else "", "순매수" if k > 0 else "순매도"
            changes.append(f"{ko} 코스피에서 {days}{side}했습니다({'합계 ' if many else ''}{total}).")
    sectors = {market: {name: [*_sums(by_code[code], 5), _trend(by_code[code], _index(now, _group(market, cfg), name))]
                        for code, name in names.items() if code in by_code} for market, names in cfg["sectors"].items()}
    week = now.etfs["date"].unique().sort()[-5:]
    etf = now.etf_flows.filter(pl.col("date").is_in(week.implode())).group_by("code").agg(
        pl.col("foreign", "institution", "person").sum())
    listed = now.etfs.filter(
        (pl.col("date") == now.as_of) & (pl.col("mcap") >= cfg["etf"]["rank_mcap"])).select("code", "name")
    ranked, ranks = listed.join(etf, on="code"), []
    for who, ko in (("foreign", "외국인"), ("institution", "기관"), ("person", "개인")):
        for side, down in (("순매수", True), ("순매도", False)):
            top = ranked.sort([who, "code"], descending=[down, False]).head(TOP)
            ranks += [PageRow(title=f"{ko} {side}", state="none", mark=won(x), text=name)
                      for name, x in top.select("name", who).iter_rows() if (x > 0) == down and x]
    wanted = {r[0] for r in page.etfs}
    return MarketFlows(
        as_of=now.as_of, changes=changes,
        indexes={name: [[span, *_sums(by_code[code], k)] for span, k in SPANS.items()] for name, code in codes.items()},
        trend_note=TREND_NOTE + (" 이 지표로 매매하는 전략은 심사에서 기각됐습니다." if any(
            s.name == "수급 오실레이터" and s.verdict == "reject" for s in page.strategies) else ""),
        trends={name: _trend(by_code[code], _index(now, cfg["indexes"][name][2], cfg["indexes"][name][3]))
                for name, code in codes.items()},
        sectors=sectors, etfs={code: [won(x) for x in sums] for code, *sums in etf.iter_rows() if code in wanted},
        etf_ranks=ranks)


def store(conn, page: MarketPage, flows: MarketFlows | None) -> None:
    conn.execute("INSERT INTO market_pages (as_of, page, flows) VALUES (%s, %s, %s) ON CONFLICT (as_of) DO UPDATE SET "
                 "page = excluded.page, flows = excluded.flows, made_at = now()",
                 (page.as_of, Jsonb(page.model_dump(mode="json")), Jsonb(flows.model_dump(mode="json")) if flows else None))
