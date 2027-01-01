"""arbiter-collect: 과거 시세 받기와 매일 수집."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

from arbiter.collect import backfill
from arbiter.settings import load_config


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(prog="arbiter-collect")
    sub = parser.add_subparsers(dest="cmd", required=True)
    fill = sub.add_parser("backfill", help="빠진 거래일의 시세를 모두 받는다")
    fill.add_argument("--start", type=dt.date.fromisoformat)
    fill.add_argument("--end", type=dt.date.fromisoformat)
    sub.add_parser("daily", help="매일 18시에 도는 수집")
    sub.add_parser("dart", help="2020~2025년 정기보고서의 재무제표를 받는다. 멈췄다가 다시 돌리면 남은 것만 받는다")
    sub.add_parser("flows", help="2020~2025년 외국인과 기관의 매매를 종목마다 받는다. 다시 돌리면 남은 것만 받는다")
    args = parser.parse_args()
    if args.cmd == "daily":
        from arbiter.beats import beat
        from arbiter.collect.daily import run_daily

        code = run_daily()
        beat("collect", "오류가 있습니다. 수집 기록을 확인하세요" if code else "", ok=not code)
        return code
    if args.cmd == "dart":
        from arbiter.collect import dart

        got = dart.run(dart.universe_stocks(), log=lambda m: print(m, flush=True))
        print(json.dumps(got, ensure_ascii=False, indent=1))
        return 1 if got["failed"] or got["stopped"] else 0
    if args.cmd == "flows":
        from arbiter.collect import kis

        got = kis.run(kis.spans(), log=lambda m: print(m, flush=True))
        print(json.dumps(got, ensure_ascii=False, indent=1))
        return 1 if got["failed"] else 0
    first = dt.date.fromisoformat(load_config("sources.yaml")["data_go_kr"]["first_date"])
    report = backfill.run(args.start or first, args.end or dt.date.today() - dt.timedelta(1),
                          log=lambda m: print(m, flush=True))
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 1 if report["failed"] or report["stopped"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
