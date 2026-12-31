"""비용: 시기별 매도 거래세, 수수료, 슬리피지."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np

from arbiter.settings import load_config


@dataclass(frozen=True)
class Costs:
    cfg: dict
    multiplier: float = 1.0

    @classmethod
    def load(cls, multiplier: float = 1.0) -> Costs:
        return cls(load_config("costs.kr.yaml"), multiplier)

    @property
    def version(self) -> int:
        return self.cfg["version"]

    def _side(self, market: np.ndarray) -> np.ndarray:
        slip = self.cfg["slippage_per_side"]
        return self.cfg["commission_per_side"] + np.where(market == "ETF", slip["etf"], slip["stock"])

    def buy(self, market: np.ndarray) -> np.ndarray:
        return self._side(market) * self.multiplier

    def sell(self, day: dt.date, market: np.ndarray) -> np.ndarray:
        rates = [r for r in self.cfg["sell_tax"] if dt.date.fromisoformat(r["from"]) <= day][-1]
        tax = np.select([market == "KOSPI", market == "ETF"], [rates["KOSPI"], self.cfg["etf_sell_tax"]],
                        rates["KOSDAQ"])
        return (self._side(market) + tax) * self.multiplier
