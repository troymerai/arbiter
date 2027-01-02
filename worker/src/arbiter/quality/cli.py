"""arbiter-quality: 모델 비교와 품질 검사."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from arbiter.quality import sets


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(prog="arbiter-quality")
    parser.add_argument("kind", choices=["check", "compare", "interpret", "practice", "test", "reprompt", "structures",
                                         "score", "sheet", "judge"])
    parser.add_argument("--model")
    parser.add_argument("--pairs", type=int, help="앞에서부터 몇 쌍만")
    parser.add_argument("--minutes", type=float, help="structures, reprompt: 이만큼 돌고 멈춘다. 다시 돌리면 이어서 푼다")
    parser.add_argument("--human", type=Path, help="judge: 직접 채점해 내려받은 파일, 또는 O와 X를 한 줄로 적은 파일")
    parser.add_argument("--by", default="사람", help="judge: 직접 채점한 쪽. 기록에 남는다")
    args = parser.parse_args()
    if args.kind in ("structures", "score", "sheet", "judge"):
        from arbiter.quality import compare

        return {"structures": lambda: compare.solve(args.model, args.minutes), "score": compare.score,
                "sheet": compare.sheet, "judge": lambda: compare.judge(args.human, args.by)}[args.kind]()
    if args.kind == "reprompt":
        from arbiter.quality import reprompt

        return reprompt.solve(args.model, args.minutes)
    if args.kind == "check":
        bad = [f"{n}: {x}" for n in ("practice.v1.yaml", "test.v1.yaml", "test.v2.yaml") for x in sets.set_problems(n)]
        print("\n".join(bad) or "문제지 세 개가 모두 괜찮습니다")
        return 1 if bad else 0
    from arbiter.quality.run import run

    print(run(args.kind, args.model, args.pairs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
