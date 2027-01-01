"""arbiter-verify: 전략 명세 파일 하나를 검증해 판결 보고서 초안을 만든다."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from arbiter.contracts import StrategySpec
from arbiter.settings import redact


def _final(draft: Path) -> int:
    from arbiter.contracts import VerdictReport
    from arbiter.jobs.final import NotAllowed, check_allowed, finalize_file
    from arbiter.jobs.trials import TrialLedger

    report = VerdictReport.model_validate(json.loads(draft.read_text(encoding="utf-8")))
    try:
        check_allowed(report)
    except NotAllowed as exc:
        print(exc)
        return 1
    print(f"{report.spec.name} ({report.verdict}): 2026년 봉인 구간을 엽니다. 이 규칙으로는 다시 열 수 없습니다.")
    if not sys.stdin.isatty() or input("계속하려면 '연다'라고 적어 주세요: ").strip() != "연다":
        print("열지 않았습니다")
        return 1
    with TrialLedger() as ledger:
        print(finalize_file(draft, ledger.conn))
    return 0


def _explore(ideas: int | None, hours: float) -> int:
    """매주 혼자 도는 일이라, 멈추면 운영 현황과 텔레그램에 남긴다."""
    from arbiter.beats import beat
    from arbiter.jobs.explore import explore_forever
    from arbiter.notify import notify

    try:
        print(json.dumps(explore_forever(ideas, hours), ensure_ascii=False))
        return 0
    except Exception as exc:
        said = f"{type(exc).__name__} {redact(str(exc))[:200]}"
        print(f"문제: {said}", flush=True)
        beat("explore", said, ok=False)
        notify(f"탐색 에이전트가 멈췄습니다\n{said}")
        return 1


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(prog="arbiter-verify")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="명세 파일들을 검증한다")
    run.add_argument("specs", nargs="+", type=Path)
    run.add_argument("--model")
    run.add_argument("--numbers-only", action="store_true", help="모델 없이 숫자와 관문까지만")
    sub.add_parser("work", help="대기열에서 일감을 받아 처리한다")
    explore = sub.add_parser("explore", help="탐색 에이전트를 돌린다. 회원의 일감이 있으면 먼저 비켜 준다")
    explore.add_argument("--ideas", type=int, help="시도할 규칙 수. 적지 않으면 config/explore.yaml의 값")
    explore.add_argument("--hours", type=float, default=8, help="이 시간이 지나면 멈춘다")
    final = sub.add_parser("final", help="초안 하나의 봉인 구간을 열어 판정을 확정한다. 한 번뿐이다")
    final.add_argument("draft", type=Path, help="보고서 폴더의 초안 .json 파일")
    args = parser.parse_args()
    if args.cmd == "final":
        return _final(args.draft)
    if args.cmd == "work":
        from arbiter.jobs.worker import work_forever

        return work_forever()
    if args.cmd == "explore":
        return _explore(args.ideas, args.hours)
    from arbiter.jobs.trials import TrialLedger
    from arbiter.jobs.verify import numbers_only, verify_specs

    specs = [StrategySpec.model_validate(json.loads(p.read_text(encoding="utf-8"))) for p in args.specs]
    if args.numbers_only:
        with TrialLedger() as ledger:
            for spec in specs:
                print(numbers_only(spec, ledger))
        return 0
    for path in verify_specs(specs, args.model):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
