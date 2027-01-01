"""오실레이터. 받은 전략 자료의 규칙만 참고해 새로 썼다. 모두 그날까지의 자료로만 계산한다.

- 거래대금 강도: 종가가 하루 폭의 어디에서 끝났나(60%)와 전날 대비 등락(40%, 하루 10%에서 자름)을 섞어 사고파는 힘을 재고,
  거래 회전율을 곱해 n일 동안 더한다. 그 흐름의 12일과 26일 지수평균 차이에서 다시 10일 지수평균을 뺀다.
- 공포와 과열: 코스피가 125일 평균에서 떨어진 정도와 10일 RSI를 지난 n일과 견준 순위의 평균. 받은 파일은 전체 기간의
  최솟값과 최댓값으로 점수를 매겨 미래 자료가 섞였다. 그래서 지난 기간하고만 견준다.
- 수급 오실레이터: 외국인과 기관이 5일 동안 순매수한 금액을 시가총액으로 나누고, 그 흐름의 12일과 26일 지수평균 차이에서
  다시 9일 지수평균을 뺀다. 참고한 파일에는 5일 합과 시가총액으로 나눈다는 것만 있어, 지수평균은 흔히 쓰는 기간으로 정했다.
- 시장 내부 강도: 거래량에 등락폭을 곱한 것 가운데 오른 종목의 몫. 0이면 모두 내린 쪽, 1이면 모두 오른 쪽에 쏠렸다.
"""

from __future__ import annotations

import numpy as np

FAST, SLOW, SIGNAL = 12, 26, 10
BAR, DAY, CLIP = 0.60, 0.40, 0.10
INDEX_AVERAGE, RSI_DAYS = 125, 10
YEAR = 252
BREADTH_DAYS = 5
SUPPLY_DAYS, SUPPLY_SIGNAL = 5, 9
MIN_IN_SECTOR = 3  # 종목이 이보다 적은 업종은 순위에 넣지 않는다


def ema(a: np.ndarray, n: int) -> np.ndarray:
    """첫 값에서 시작하는 지수평균. 열마다 빈 값이 끝난 날부터 센다."""
    out, k = np.full_like(a, np.nan), 2 / (n + 1)
    for t in range(a.shape[0]):
        before = out[t - 1] if t else np.full(a.shape[1:], np.nan)
        out[t] = np.where(np.isnan(before), a[t], np.where(np.isnan(a[t]), before, before + k * (a[t] - before)))
    return out


def moving_mean(a: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(a, np.nan, dtype=float)
    if a.shape[0] >= n:
        out[n - 1:] = np.lib.stride_tricks.sliding_window_view(a, n, axis=0).mean(axis=-1)
    return out


def rank_in_past(a: np.ndarray, n: int) -> np.ndarray:
    """오늘을 포함한 지난 n일 가운데 오늘 값보다 작거나 같은 날의 비율 (0~100). 하루라도 비면 NaN."""
    out = np.full_like(a, np.nan, dtype=float)
    if a.shape[0] >= n:
        windows = np.lib.stride_tricks.sliding_window_view(a, n, axis=0)
        ok = np.isfinite(windows).all(axis=-1)
        out[n - 1:] = np.where(ok, (windows <= windows[..., -1:]).mean(axis=-1) * 100, np.nan)
    return out


def flow_osc(close: np.ndarray, place: np.ndarray, turnover: np.ndarray, n: int) -> np.ndarray:
    move = np.full_like(close, np.nan)
    move[1:] = np.clip(close[1:] / close[:-1] - 1, -CLIP, CLIP) / CLIP
    flow = (BAR * place + DAY * move) * turnover * 100  # 거래가 없던 날은 회전율이 0이라 0이다
    return np.where(np.isfinite(close), _macd_gap(moving_mean(flow, n) * n, SIGNAL), np.nan)


def _macd_gap(line: np.ndarray, signal: int) -> np.ndarray:
    macd = ema(line, FAST) - ema(line, SLOW)
    started = np.isfinite(line).cumsum(axis=0) > SLOW + signal  # 지수평균이 자리 잡기 전의 값은 쓰지 않는다
    return np.where(started, macd - ema(macd, signal), np.nan)


def supply_osc(share: np.ndarray) -> np.ndarray:
    """share는 며칠 동안의 순매수를 시가총액으로 나눈 값."""
    return np.where(np.isfinite(share), _macd_gap(share, SUPPLY_SIGNAL), np.nan)


def sector_strength(gain: np.ndarray, member: np.ndarray, sector: np.ndarray) -> np.ndarray:
    """업종마다 종목군에 든 종목의 평균 수익률을 구하고, 업종들 가운데 몇 번째인지(0~100)를 그 업종의 종목에 준다."""
    out, names = np.full_like(gain, np.nan), [s for s in np.unique(sector) if s]
    if not names:
        return out
    use = member & np.isfinite(gain)
    mean = np.full((gain.shape[0], len(names)), np.nan)
    for k, name in enumerate(names):
        mine = sector == name
        count, total = use[:, mine].sum(axis=1), np.where(use[:, mine], gain[:, mine], 0.0).sum(axis=1)
        mean[:, k] = np.where(count >= MIN_IN_SECTOR, total / np.maximum(count, 1), np.nan)
    known = np.isfinite(mean)
    below = (np.where(known, mean, np.inf)[:, None, :] <= mean[:, :, None]).sum(axis=2)
    rank = np.where(known, below / np.maximum(known.sum(axis=1), 1)[:, None] * 100, np.nan)
    for k, name in enumerate(names):
        out[:, sector == name] = rank[:, [k]]
    return out


def rsi(close: np.ndarray, n: int) -> np.ndarray:
    step = np.full_like(close, np.nan, dtype=float)
    step[1:] = np.diff(close)
    up, down = moving_mean(np.maximum(step, 0), n), moving_mean(np.maximum(-step, 0), n)
    whole = up + down
    return np.where(whole > 0, 100 * up / np.where(whole > 0, whole, 1), np.where(np.isfinite(whole), 50.0, np.nan))


def fear_greed(index: np.ndarray, n: int) -> np.ndarray:
    gap = index / moving_mean(index, INDEX_AVERAGE) - 1
    return (rank_in_past(gap, n) + rank_in_past(rsi(index, RSI_DAYS), n)) / 2


def breadth(close: np.ndarray, volume: np.ndarray, member: np.ndarray, n: int) -> np.ndarray:
    move = np.zeros_like(close)
    move[1:] = np.nan_to_num(close[1:] / close[:-1] - 1)
    size = np.where(member, np.nan_to_num(volume) * np.abs(move), 0.0)
    up, whole = np.where(move > 0, size, 0.0).sum(axis=1), size.sum(axis=1)
    share = np.where(whole > 0, up / np.where(whole > 0, whole, 1), np.nan)
    share[1:] = np.where(np.isnan(share[1:]), 0.5, share[1:])  # 아무 움직임이 없던 날은 어느 쪽도 아니다
    return rank_in_past(moving_mean(share, n), YEAR)


def lowest_before(line: np.ndarray, n: int) -> np.ndarray:
    """오늘을 뺀 직전 n일의 가장 낮은 값."""
    out = np.full_like(line, np.nan)
    if line.shape[0] > n:
        out[n:] = np.lib.stride_tricks.sliding_window_view(line, n).min(axis=1)[:-1]
    return out
