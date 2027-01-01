"""받아 둔 XBRL에서 재무 값을 읽어, 그날 알 수 있던 값의 표로 만든다.

보고서를 접수한 순서대로 하나씩 넣으며, 그때까지 나온 보고서만으로 값을 계산한다. 정정본의 값은 정정한 날 뒤로만 쓰인다.
XBRL을 읽는 방법은 TRACER의 facts/loader.py를 옮겨 와 필요한 계정만 남긴 것이다.

연결재무제표가 있으면 연결을, 없으면 별도를 쓴다. 자본과 순이익은 지배기업 주주의 몫을 먼저 쓴다.
"""

from __future__ import annotations

import calendar
import datetime as dt
import io
import json
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

import polars as pl
from lxml import etree

from arbiter.collect.dart import FOLDER, NAME
from arbiter.settings import CLEAN

XBRLI = "{http://www.xbrl.org/2003/instance}"
SCOPE = {"ConsolidatedMember": "연결", "SeparateMember": "별도"}
STANDARD = {"ifrs-full", "ifrs", "dart"}
# 앞에 있는 이름을 먼저 쓴다
BALANCE = {"assets": ("Assets",), "equity": ("EquityAttributableToOwnersOfParent", "Equity")}
FLOW = {"operating": ("OperatingIncomeLoss",), "net": ("ProfitLossAttributableToOwnersOfParent", "ProfitLoss"),
        "revenue": ("Revenue",)}
WANTED = {name for names in (*BALANCE.values(), *FLOW.values()) for name in names}
MAX_AGE = 200  # 접수하고 이만큼 지났는데 새 보고서가 없으면 그 값은 더 쓰지 않는다


@dataclass(frozen=True)
class Filed:
    """보고서 하나에서 읽은 값. 없는 값은 None이다."""

    stock: str
    rcept_no: str
    filed: dt.date
    end: dt.date  # 보고서가 다루는 기간의 끝
    months: int  # 사업연도 첫 달부터 센 달수 (3, 6, 9, 12)
    scope: str
    values: dict[str, float | None]  # assets, equity, 그리고 이익 계정마다 _ytd, _ytd_before, _q, _q_before


def month_end(year: int, month: int) -> dt.date:
    return dt.date(year, month, calendar.monthrange(year, month)[1])


def _months(start: dt.date, end: dt.date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month + 1


def read_instance(body: bytes) -> dict[tuple[str, str, dt.date | None, dt.date], float]:
    """(계정, 연결이나 별도, 시작일, 끝날)마다의 값. 부문별이나 자본 항목별 값은 뺀다. 원화가 아니면 비어 있다."""
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        name = next((n for n in z.namelist() if n.lower().endswith(".xbrl")), None)
        if name is None:
            return {}
        # 회사가 만든 파일이라 네임스페이스 주소가 잘못된 것이 있다
        root = etree.fromstring(z.read(name), etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False))
    if root is None:
        return {}
    places, won = {}, set()
    for node in root.iter(f"{XBRLI}context"):
        members = [e for e in node.iter() if isinstance(e.tag, str) and e.tag.endswith("Member")]
        scope = SCOPE.get((members[0].text or "").strip().split(":")[-1]) if len(members) == 1 else None
        dates = {etree.QName(e).localname: (e.text or "").strip()[:10]
                 for e in node.iter(f"{XBRLI}startDate", f"{XBRLI}endDate", f"{XBRLI}instant")}
        end = dates.get("instant") or dates.get("endDate")
        if scope and end:
            start = dates.get("startDate")
            places[node.get("id")] = (scope, dt.date.fromisoformat(start) if start else None, dt.date.fromisoformat(end))
    for node in root.iter(f"{XBRLI}unit"):
        if any((e.text or "").strip().endswith("KRW") for e in node.iter(f"{XBRLI}measure")):
            won.add(node.get("id"))
    out: dict = {}
    for node in root:
        if not isinstance(node.tag, str) or node.prefix not in STANDARD or not (node.text or "").strip():
            continue
        name, place = etree.QName(node).localname, places.get(node.get("contextRef"))
        if name not in WANTED or place is None or node.get("unitRef") not in won:
            continue
        try:
            out.setdefault((name, *place), float(Decimal(node.text.strip())))
        except InvalidOperation:
            continue
    return out


def _first(facts: dict, names: Iterable[str], scope: str, start: dt.date | None, end: dt.date) -> float | None:
    return next((facts[k] for n in names if (k := (n, scope, start, end)) in facts), None)


def _year_before(d: dt.date) -> dt.date:
    return month_end(d.year - 1, d.month) if d == month_end(d.year, d.month) else d.replace(year=d.year - 1)


def read_filing(row: dict, body: bytes) -> Filed | None:
    """목록의 한 줄과 XBRL에서 보고서 하나의 값을 꺼낸다. 자산총계나 이익을 못 찾으면 None."""
    kind, year, month = NAME.search(row["report_nm"]).groups()  # type: ignore[union-attr]
    end, facts = month_end(int(year), int(month)), read_instance(body)
    for scope in ("연결", "별도"):
        assets = _first(facts, BALANCE["assets"], scope, None, end)
        starts = {k[2] for k in facts if k[0] in FLOW["operating"] + FLOW["net"] and k[1] == scope and k[3] == end and k[2]}
        spans = {_months(s, end): s for s in starts}
        whole = {"사업보고서": 12, "반기보고서": 6}.get(kind) or max((m for m in spans if m in (3, 9)), default=0)
        if not assets or assets <= 0 or whole not in spans:
            continue
        values: dict[str, float | None] = {"assets": assets, "equity": _first(facts, BALANCE["equity"], scope, None, end)}
        for key, names in FLOW.items():
            for label, length in (("ytd", whole), ("q", 3)):
                start = spans.get(length)
                values[f"{key}_{label}"] = _first(facts, names, scope, start, end) if start else None
                values[f"{key}_{label}_before"] = (
                    _first(facts, names, scope, _year_before(start), _year_before(end)) if start else None)
        # 저녁에 낸 것은 목록의 날짜가 하루 늦고, 나중에 다시 올린 것은 목록에 처음 날짜가 남는다. 둘 가운데 늦은 날을 쓴다
        filed = dt.datetime.strptime(max(row["rcept_dt"], row["rcept_no"][:8]), "%Y%m%d").date()
        return Filed(row["stock"], row["rcept_no"], filed, end, whole, scope, values)
    return None


def _back(end: dt.date, months: int) -> dt.date:
    at = end.year * 12 + end.month - 1 - months
    return month_end(at // 12, at % 12 + 1)


def snapshot(known: dict[dt.date, Filed]) -> dict | None:
    """그때까지 나온 보고서로 계산한 값. 가장 최근 기간을 쓴다."""
    now = known[max(known)]
    v, scope = now.values, now.scope

    def other(back: int, months: int) -> Filed | None:
        found = known.get(_back(now.end, back))
        return found if found and found.months == months and found.scope == scope else None

    def year(key: str) -> float | None:
        """최근 네 분기의 합: 올해 누적 + 지난 사업연도 - 지난해 같은 기간 누적."""
        if now.months == 12:
            return v[f"{key}_ytd"]
        last = other(now.months, 12)
        parts = (v[f"{key}_ytd"], last and last.values[f"{key}_ytd"], v[f"{key}_ytd_before"])
        return None if any(x is None for x in parts) else parts[0] + parts[1] - parts[2]

    def quarter(key: str) -> tuple[float | None, float | None]:
        """최근 분기와 1년 전 같은 분기. 사업보고서에는 4분기만의 값이 없어, 한 해에서 9개월 누적을 뺀다."""
        if now.months != 12:
            return v[f"{key}_q"], v[f"{key}_q_before"]
        nine = other(3, 9)
        if nine is None:
            return None, None
        pairs = [(v[f"{key}_ytd{x}"], nine.values[f"{key}_ytd{x}"]) for x in ("", "_before")]
        return tuple(None if a is None or b is None else a - b for a, b in pairs)  # type: ignore[return-value]

    q, q_before = quarter("operating")
    return {"stock": now.stock, "rcept_no": now.rcept_no, "end": now.end, "scope": scope, "assets": v["assets"],
            "equity": v["equity"], "operating_year": year("operating"), "net_year": year("net"),
            "operating_q": q, "operating_q_before": q_before}


COLUMNS = {"stock": pl.String, "known": pl.Date, "until": pl.Date, "rcept_no": pl.String, "end": pl.Date, "scope": pl.String,
           "assets": pl.Float64, "equity": pl.Float64, "operating_year": pl.Float64, "net_year": pl.Float64,
           "operating_q": pl.Float64, "operating_q_before": pl.Float64}


def _far(a: float, b: float) -> bool:
    """열 배 넘게 다른가."""
    return max(a, b) > 10 * min(a, b)


def timeline(filed: list[Filed]) -> list[dict]:
    """한 회사의 보고서를 접수 순서대로 넣으며, 값이 바뀐 때마다 한 줄. known은 접수한 다음 날이다."""
    known: dict[dt.date, Filed] = {}
    out: list[dict] = []
    size, odd = None, None  # 믿은 마지막 자산과, 믿지 않고 넘긴 자산
    for f in sorted(filed, key=lambda x: x.rcept_no):
        assets = f.values["assets"]
        if size and _far(assets, size) and (odd is None or _far(assets, odd)):
            odd = assets  # 천 원을 원으로 적은 것 같은 단위 실수로 본다. 다음 보고서도 그 크기면 그때부터 믿는다
            continue
        size, odd = assets, None
        known[f.end] = f
        row = snapshot(known)
        latest = known[max(known)]
        row |= {"known": f.filed + dt.timedelta(1), "until": latest.filed + dt.timedelta(MAX_AGE)}
        out.append(row)
    return out


def _company(folder: Path) -> tuple[list[dict], list[str]]:
    rows = json.loads((folder / "filings.json").read_text(encoding="utf-8"))
    found, unread = [], []
    for r in rows:
        path = folder / f"{r['rcept_no']}.zip"
        if not path.exists():
            continue
        try:
            got = read_filing(r, path.read_bytes())
        except (etree.XMLSyntaxError, ValueError, zipfile.BadZipFile):
            got = None
        if got is None:
            unread.append(f"{r['stock']} {r['rcept_no']} {r['report_nm'].strip()}")
        else:
            found.append(got)
    return timeline(found), unread


def build(folder: Path = FOLDER, workers: int = 5) -> tuple[pl.DataFrame, list[str]]:
    from concurrent.futures import ProcessPoolExecutor

    companies = sorted(p.parent for p in folder.glob("*/filings.json"))
    rows, unread = [], []
    with ProcessPoolExecutor(workers) as pool:
        for some, bad in pool.map(_company, companies, chunksize=8):
            rows += some
            unread += bad
    return pl.DataFrame(rows, schema=COLUMNS, orient="row").sort("stock", "known", "rcept_no"), unread


def check(table: pl.DataFrame, unread: list[str]) -> dict:
    """저장하기 전에 본다. wrong이 비어 있어야 저장한다. strange는 사람이 눈으로 볼 것이다."""
    filed = pl.col("rcept_no").str.slice(0, 8).str.to_date("%Y%m%d")
    early = table.filter(pl.col("known") <= filed)  # 접수한 날이나 그 전에 쓰이면 미래를 본 것이다
    order = table.filter(pl.col("end") >= pl.col("known"))
    jump = table.with_columns(
        before=pl.col("assets").shift(1).over("stock")).filter((pl.col("assets") / pl.col("before")).log10().abs() > 1)
    empty = [pl.col(c).is_null().mean().round(3).alias(f"no_{c}")
             for c in ("equity", "net_year", "operating_year", "operating_q")]
    per_year = table.group_by(pl.col("known").dt.year().alias("year")).agg(
        pl.col("stock").n_unique().alias("companies"), pl.len().alias("reports"), *empty).sort("year")

    def brief(rows: pl.DataFrame) -> list[str]:
        return [f"{r['stock']} {r['rcept_no']}" for r in rows.head(20).to_dicts()]

    return {"rows": table.height, "companies": table["stock"].n_unique(), "unread": len(unread),
            "unread_examples": unread[:10], "wrong": brief(early) + brief(order), "per_year": per_year.to_dicts(),
            "strange": {"자본이 자산보다 큼": brief(table.filter(pl.col("equity") > pl.col("assets"))),
                        "순이익이 자산보다 큼": brief(table.filter(pl.col("net_year").abs() > pl.col("assets"))),
                        "자산이 열 배 넘게 바뀜": brief(jump)}}


def write(table: pl.DataFrame, folder: Path = CLEAN) -> Path:
    path = folder / "fundamentals.parquet"
    table.write_parquet(path)
    return path
