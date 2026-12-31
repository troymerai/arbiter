"""빠진 날 채우기. 처음 한 번의 과거 시세 받기와 매일 수집이 같은 코드를 쓴다."""

from __future__ import annotations

import datetime as dt
import json
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

from arbiter.collect.public_data import DATASETS, CollectError, DailyLimitReached, DayResult, PublicData, raw_path
from arbiter.settings import RAW, load_config

EMPTY_DAYS = RAW / "empty_days.json"  # 평일인데 시세가 없는 날. 뒤 날짜의 시세가 있을 때만 휴장으로 굳힌다


def weekdays(start: dt.date, end: dt.date) -> list[dt.date]:
    days = (end - start).days + 1
    return [d for i in range(days) if (d := start + dt.timedelta(i)).weekday() < 5]


def load_closed() -> set[dt.date]:
    if not EMPTY_DAYS.exists():
        return set()
    return {dt.date.fromisoformat(d) for d in json.loads(EMPTY_DAYS.read_text())}


def missing_days(start: dt.date, end: dt.date, datasets: Iterable[str] = DATASETS,
                 recheck_from: dt.date | None = None) -> list[dt.date]:
    """recheck_from부터의 휴장일은 다시 물어본다. 늦게 올라온 날을 휴장으로 굳히지 않기 위해서다."""
    closed = {d for d in load_closed() if recheck_from is None or d < recheck_from}
    return [
        d for d in weekdays(start, end)
        if d not in closed and not all(raw_path(s, d).exists() for s in datasets)
    ]


def run(
    start: dt.date, end: dt.date, *, api: PublicData | None = None, workers: int = 4,
    log: Callable[[str], None] = print, record: Callable[[DayResult | None, str, dt.date, str], None] | None = None,
    recheck_from: dt.date | None = None,
) -> dict:
    """빠진 날을 오래된 순서로 채운다. 한도에 닿으면 멈추고, 다음 실행이 이어서 받는다."""
    api = api or PublicData()
    minimum = {k: v["min_rows"] for k, v in load_config("sources.yaml")["data_go_kr"]["datasets"].items()}
    todo, stop = missing_days(start, end, recheck_from=recheck_from), threading.Event()
    empty: list[dt.date] = []
    failed: list[str] = []
    done = 0

    def one(dataset: str, day: dt.date) -> DayResult | None:
        if stop.is_set():
            return None
        if raw_path(dataset, day).exists():
            return DayResult(dataset, day, -1, raw_path(dataset, day))
        return api.fetch_day(dataset, day)

    with ThreadPoolExecutor(workers) as pool:
        for n, day in enumerate(todo, 1):
            futures = {s: pool.submit(one, s, day) for s in DATASETS}
            got: dict[str, int] = {}
            for name, future in futures.items():
                try:
                    result = future.result()
                    if result is not None:
                        got[name] = result.rows
                        if record:
                            record(result, name, day, "ok" if result.rows else "empty")
                except DailyLimitReached as exc:
                    stop.set()
                    log(f"멈춤: {exc}")
                except CollectError as exc:
                    failed.append(f"{day} {name}: {exc}")
                    if record:
                        record(None, name, day, str(exc))
            if stop.is_set():
                break
            if len(got) == len(DATASETS) and not any(got.values()):
                empty.append(day)
            else:
                done += 1
                failed += [
                    f"{day} {s}: {c}행은 너무 적습니다 (최소 {minimum[s]})"
                    for s, c in got.items() if 0 <= c < minimum[s]
                ]
            if n % 100 == 0:
                log(f"{n}/{len(todo)} {day} 호출 {api.calls}번")
    last = max((d for d in weekdays(start, end) if raw_path("stock", d).exists()), default=None)
    if last:
        found = load_closed() | {d for d in empty if d < last}
        closed = {d for d in found if not raw_path("stock", d).exists()}
        EMPTY_DAYS.parent.mkdir(parents=True, exist_ok=True)
        EMPTY_DAYS.write_text(json.dumps(sorted(d.isoformat() for d in closed)))
    pending = [d.isoformat() for d in empty if last is None or d > last]
    return {"asked": len(todo), "saved_days": done, "closed": len(empty) - len(pending), "pending": pending,
            "failed": failed, "calls": api.calls, "stopped": stop.is_set()}
