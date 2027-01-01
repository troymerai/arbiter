"""시도 횟수 기록장. 돌려 본 규칙은 실패까지 모두 센다. DB 권한과 트리거가 고치기와 지우기를 막는다."""

from __future__ import annotations

import psycopg
from psycopg.types.json import Jsonb

from arbiter.contracts import BacktestResult, StrategySpec
from arbiter.settings import pg_dsn


class TrialLedger:
    """같은 규칙을 같은 자료로 다시 돌린 것은 한 번으로 센다."""

    def __init__(self, dsn: str | None = None):
        self.conn = psycopg.connect(dsn or pg_dsn(), autocommit=True, connect_timeout=5)

    def __enter__(self) -> TrialLedger:
        return self

    def __exit__(self, *_: object) -> None:
        self.conn.close()

    def count_with(self, spec: StrategySpec, segment: str) -> int:
        """이 규칙까지 넣은 같은 계열의 시도 횟수. 탐색 에이전트의 규칙은 계열이 달라도 탐색이 본 것을 모두 센다."""
        others = " OR rule_hash IN (SELECT rule_hash FROM explore_log)" if spec.source == "explorer" else ""
        row = self.conn.execute(
            f"SELECT count(DISTINCT rule_hash) FROM trial_ledger WHERE (family = %s{others}) AND segment = %s "
            "AND rule_hash <> %s", (spec.family, segment, spec.rule_hash())).fetchone()
        return row[0] + 1

    def count_reviews(self, family: str) -> int:
        """통과하지 못한 전략을 다시 심사한 횟수. 다시 볼 때마다 우연히 통과할 기회가 늘어난다."""
        return self.conn.execute("SELECT count(*) FROM trial_ledger WHERE family = %s AND segment = 'review'",
                                 (family,)).fetchone()[0]

    def record(self, spec: StrategySpec, result: BacktestResult) -> bool:
        done = self.conn.execute(
            """INSERT INTO trial_ledger (family, rule_hash, segment, result_id, data_version, excess_cagr, gates)
               VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (family, segment, result_id) DO NOTHING""",
            (spec.family, spec.rule_hash(), result.segment, result.result_id, result.data_version,
             result.runs["base"].excess_cagr, Jsonb({g.gate: g.outcome for g in result.gates})))
        return done.rowcount == 1
