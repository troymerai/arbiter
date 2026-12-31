"""arbiter-market: 원본을 백테스트용 시세로 바꾸고 검사한다."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(prog="arbiter-market")
    parser.add_argument("cmd", choices=["build", "check"])
    args = parser.parse_args()
    if args.cmd == "build":
        from arbiter.collect.ecos import update_cd91
        from arbiter.market.clean import build_all

        rates = update_cd91(dt.date.today())
        print(json.dumps(build_all() | {"cd91": rates}, ensure_ascii=False, indent=1))
        return 0
    from arbiter.market.checks import run_checks

    report = run_checks()
    print(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
