"""arbiter-portfolio: 모의 포트폴리오를 만들고 전략을 추적한다."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from arbiter.beats import beat
from arbiter.contracts import VerdictReport
from arbiter.family import with_family
from arbiter.jobs import portfolio
from arbiter.jobs.verify import REPORTS
from arbiter.market.store import SealError
from arbiter.settings import pg_dsn


def seed(conn, folder: Path) -> list[str]:
    """명령줄로 검증한 전략의 보고서를 ARBITER가 낸 전략으로 기록장에 올린다.

    같은 규칙을 코드를 고쳐 가며 여러 번 검증했으면 가장 나중 것만 올린다. 같은 보고서는 한 번만 올린다.
    """
    newest: dict[str, tuple[Path, dict, VerdictReport]] = {}
    for path in sorted(folder.glob("vr-*.page.json"), key=lambda p: p.stat().st_mtime_ns):
        if not path.name.startswith("vr-q"):  # vr-q는 회원이 웹에서 맡긴 것
            report = json.loads((folder / path.name.replace(".page.json", ".json")).read_text(encoding="utf-8"))
            made = VerdictReport.model_validate(report)
            newest[made.spec.rule_hash()] = (path, report, made)
    done = []
    for path, report, made in newest.values():
        result = json.loads((folder / path.name.replace(".page.json", ".result.json")).read_text(encoding="utf-8"))
        spec = with_family(made.spec)
        with conn.transaction():
            sid = conn.execute("SELECT add_system_strategy(%s, %s, %s, %s)", (
                spec.name, spec.family, Jsonb(spec.model_dump(mode="json")), spec.rule_hash())).fetchone()[0]
            if conn.execute("SELECT 1 FROM verdict_ledger WHERE strategy_id = %s AND report ->> 'report_id' = %s",
                            (sid, made.report_id)).fetchone():
                continue
            conn.execute(
                "INSERT INTO verdict_ledger (strategy_id, rule_hash, family, verdict, draft, report, result, page, kind) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (sid, spec.rule_hash(), spec.family, made.verdict, made.draft, Jsonb(report), Jsonb(result),
                 Jsonb(json.loads(path.read_text(encoding="utf-8"))), "first" if made.draft else "final"))
        done.append(f"{spec.name}: {made.verdict}")
    return done


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(prog="arbiter-portfolio")
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("seed", help="명령줄로 검증한 전략의 보고서를 기록장에 올린다")
    add.add_argument("folder", nargs="?", type=Path, default=REPORTS)
    again = sub.add_parser("replay", help="지난해를 다시 돌려 화면과 계산을 확인한다")
    again.add_argument("--year", type=int, default=2025)
    sub.add_parser("update", help="실제 추적을 오늘까지 잇는다")
    args = parser.parse_args()
    with psycopg.connect(pg_dsn(), autocommit=True, connect_timeout=5) as conn:
        if args.cmd == "seed":
            print("\n".join(seed(conn, args.folder)) or "새로 올릴 보고서가 없습니다")
        elif args.cmd == "replay":
            page, tracks = portfolio.replay(conn, args.year)
            portfolio.store(conn, page, tracks)
            print(f"{page.started}부터 {page.as_of}까지, 전략 {len(tracks)}개. {page.columns[0]} {page.metrics[0][1]}, "
                  f"{page.columns[1]} {page.metrics[0][2]}")
        else:
            try:
                page, tracks = portfolio.live(conn)
            except SealError as exc:
                print(exc)
                return 1
            portfolio.store(conn, page, tracks)
            said = f"{page.as_of}까지 이었습니다. 전략 {len(tracks)}개"
            beat("portfolio", said, conn=conn)
            print(said)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
