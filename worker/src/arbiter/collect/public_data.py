"""공공데이터포털(금융위원회) 하루 치 받기. 받은 응답을 그대로 날짜별로 남긴다."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from arbiter.settings import RAW, load_config, redact, secret

DATASETS = ("stock", "etf", "index", "listed")


class CollectError(RuntimeError):
    """다시 받아 볼 만한 실패."""


class DailyLimitReached(RuntimeError):
    """하루 호출 한도. 오늘은 그만 부른다."""


@dataclass(frozen=True)
class DayResult:
    dataset: str
    date: dt.date
    rows: int
    path: Path | None


def raw_path(dataset: str, date: dt.date) -> Path:
    return RAW / dataset / f"{date:%Y}" / f"{date:%Y%m%d}.json.gz"


def parse_body(text: str) -> tuple[list[dict], int]:
    """응답에서 행과 전체 행 수를 꺼낸다. 오류는 HTTP 200이어도 XML로 올 수 있다."""
    try:
        response = json.loads(text)["response"]
        header, body = response["header"], response.get("body") or {}
    except (ValueError, KeyError, TypeError) as exc:
        if "LIMITED_NUMBER" in text or "<returnReasonCode>22<" in text:
            raise DailyLimitReached("하루 호출 한도를 넘었습니다") from exc
        raise CollectError(f"JSON이 아닌 응답: {redact(text[:200])}") from exc
    code = str(header.get("resultCode"))
    if code == "22":
        raise DailyLimitReached("하루 호출 한도를 넘었습니다")
    if code != "00":
        raise CollectError(f"오류 코드 {code}: {redact(str(header.get('resultMsg')))}")
    items = body.get("items") or {}
    rows = items.get("item", []) if isinstance(items, dict) else items
    return ([rows] if isinstance(rows, dict) else list(rows)), int(body.get("totalCount") or 0)


class PublicData:
    def __init__(self, client: httpx.Client | None = None, sleep=time.sleep):
        self.cfg = load_config("sources.yaml")["data_go_kr"]
        self.client = client or httpx.Client(timeout=90, limits=httpx.Limits(max_connections=8))
        self.sleep = sleep
        self.calls = 0

    def _get(self, dataset: str, date: dt.date, page: int) -> tuple[list[dict], int]:
        url = f"{self.cfg['base_url']}/{self.cfg['datasets'][dataset]['path']}"
        params = {
            "serviceKey": secret("DATA_GO_KR_API_KEY"),
            "resultType": "json",
            "basDt": f"{date:%Y%m%d}",
            "numOfRows": self.cfg["page_size"],
            "pageNo": page,
        }
        last: Exception | None = None
        for attempt in range(3):  # 3번까지, 간격을 늘려 가며
            if attempt:
                self.sleep(2 * 3**attempt)
            if self.calls >= self.cfg["daily_call_limit"]:
                raise DailyLimitReached("설정한 하루 호출 수에 닿았습니다")
            self.calls += 1
            try:
                reply = self.client.get(url, params=params)
                if reply.status_code == 429:
                    raise DailyLimitReached("호출 한도 응답(429)")
                if reply.status_code != 200:
                    raise CollectError(f"HTTP {reply.status_code}")
                return parse_body(reply.text)
            except (httpx.HTTPError, CollectError) as exc:
                last = CollectError(f"{dataset} {date}: {type(exc).__name__} {redact(str(exc))[:200]}")
        raise last  # type: ignore[misc]

    def fetch_day(self, dataset: str, date: dt.date) -> DayResult:
        """하루 치를 받아 저장한다. 같은 날을 두 번 받아도 결과는 같다."""
        rows, total = self._get(dataset, date, 1)
        page = 1
        while len(rows) < total:
            page += 1
            more, _ = self._get(dataset, date, page)
            if not more:
                raise CollectError(f"{dataset} {date}: 전체 {total}행 중 {len(rows)}행만 왔습니다")
            rows += more
        wrong = [r for r in rows if r.get("basDt") != f"{date:%Y%m%d}"]
        if wrong:
            raise CollectError(f"{dataset} {date}: 다른 날짜의 행이 {len(wrong)}개 섞였습니다")
        if not rows:
            return DayResult(dataset, date, 0, None)
        path = raw_path(dataset, date)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
        tmp.write_bytes(gzip.compress(payload, compresslevel=6, mtime=0))
        os.replace(tmp, path)
        return DayResult(dataset, date, len(rows), path)


def read_raw(dataset: str, date: dt.date) -> list[dict]:
    return json.loads(gzip.decompress(raw_path(dataset, date).read_bytes()))
