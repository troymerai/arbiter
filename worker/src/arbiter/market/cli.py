"""arbiter-market: 원본을 백테스트용 시세로 바꾸고 검사한다."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(prog="arbiter-market")
    parser.add_argument("cmd", choices=["build", "check", "facts", "investors"],
                        help="build: 시세 만들기, check: 시세 검사, facts: 받아 둔 정기보고서에서 재무 값 만들기, "
                             "investors: 받아 둔 매매동향에서 외국인과 기관의 순매수와 업종 만들기")
    args = parser.parse_args()
    if args.cmd == "build":
        from arbiter.collect.ecos import update_cd91
        from arbiter.market.clean import build_all

        rates = update_cd91(dt.date.today())
        print(json.dumps(build_all() | {"cd91": rates}, ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "facts":
        from arbiter.market import fundamentals as f

        table, unread = f.build()
        report = f.check(table, unread)
        print(json.dumps(report, ensure_ascii=False, indent=1, default=str))
        if report["wrong"]:
            print("틀린 줄이 있어 저장하지 않았습니다")
            return 1
        print(f.write(table))
        return 0
    if args.cmd == "investors":
        from arbiter.market import investors as v
        from arbiter.market.store import load_clean

        table, named = v.build(), v.sectors()
        report = v.check(table, named, load_clean("stock").prices)
        print(json.dumps(report, ensure_ascii=False, indent=1, default=str))
        if report["wrong"]:
            print("틀린 것이 있어 저장하지 않았습니다")
            return 1
        print(v.write(table, named))
        return 0
    from arbiter.market.checks import run_checks

    report = run_checks()
    print(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
