"""arbiter-quality: 모델 비교와 품질 검사."""

from __future__ import annotations

import argparse
import sys

from arbiter.quality import sets


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(prog="arbiter-quality")
    parser.add_argument("kind", choices=["check", "compare", "practice", "test"])
    parser.add_argument("--model")
    parser.add_argument("--pairs", type=int, help="앞에서부터 몇 쌍만")
    args = parser.parse_args()
    if args.kind == "check":
        bad = [f"{n}: {x}" for n in ("practice.v1.yaml", "test.v1.yaml") for x in sets.set_problems(n)]
        print("\n".join(bad) or "문제지 두 개가 모두 괜찮습니다")
        return 1 if bad else 0
    from arbiter.quality.run import run

    print(run(args.kind, args.model, args.pairs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
