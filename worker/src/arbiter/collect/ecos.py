"""한국은행 ECOS: 91일 CD 금리. 샤프와 소르티노 비율의 무위험 금리로 쓴다."""

from __future__ import annotations

import datetime as dt

import httpx
import polars as pl

from arbiter.collect.public_data import CollectError
from arbiter.settings import CLEAN, SEALED, load_config, redact, secret


def fetch_cd91(start: dt.date, end: dt.date, client: httpx.Client | None = None) -> pl.DataFrame:
    cfg = load_config("sources.yaml")["ecos"]
    client = client or httpx.Client(timeout=60)
    url = (f"{cfg['base_url']}/StatisticSearch/{secret('ECOS_API_KEY')}/json/kr/1/10000/"
           f"{cfg['cd91']['stat']}/D/{start:%Y%m%d}/{end:%Y%m%d}/{cfg['cd91']['item']}")
    try:
        body = client.get(url).json()
    except (httpx.HTTPError, ValueError) as exc:
        raise CollectError(f"ECOS: {redact(str(exc))[:200]}") from exc
    if "StatisticSearch" not in body:
        raise CollectError(f"ECOS: {redact(str(body))[:200]}")
    found = body["StatisticSearch"]
    if int(found["list_total_count"]) > len(found["row"]):
        raise CollectError("ECOS: 한 번에 다 오지 않았습니다")
    return pl.DataFrame({"date": [dt.datetime.strptime(r["TIME"], "%Y%m%d").date() for r in found["row"]],
                         "rate": [float(r["DATA_VALUE"]) / 100 for r in found["row"]]}).sort("date")


def update_cd91(today: dt.date) -> int:
    from arbiter.market.clean import split_write

    df = fetch_cd91(dt.date(2019, 12, 1), today)
    split_write(df, "cd91", CLEAN, SEALED)
    return df.height
