"""Empirical forward-return frequencies conditioned on valuation bucket.

These are descriptive historical frequencies, not statistical guarantees.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def wilson_interval(wins: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return (float("nan"), float("nan"))
    p = wins / n; den = 1 + z * z / n
    center = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, center - half), min(1.0, center + half)


def confidence_label(n: int) -> str:
    if n < 20: return "样本不足"
    if n < 50: return "低"
    if n < 100: return "中"
    return "相对较高*"


def cheapness_rank(val: pd.DataFrame, metric: str, direction: str) -> pd.Series:
    """Point-in-time expanding rank where 0=cheapest, 100=most expensive.

    The rank at each historical week uses only observations known by then,
    avoiding the look-ahead bias of ranking old weeks against future extremes.
    """
    asc = val[metric + "_pct"].astype(float) if metric + "_pct" in val else val[metric].rank(method="average", pct=True) * 100.0
    return asc if direction == "low_cheap" else 100.0 - asc


def forward_frequencies(val: pd.DataFrame, px: pd.DataFrame, metric: str, direction: str,
                        probability_cfg: dict) -> dict:
    buckets = int(probability_cfg.get("buckets", 10)); cost = float(probability_cfg.get("round_trip_cost", 0.001))
    rank = cheapness_rank(val, metric, direction)
    bucket_series = np.minimum(buckets - 1, np.floor(rank.to_numpy() / (100.0 / buckets))).astype(int)
    current_bucket = int(bucket_series[-1]); prices = px["close"].to_numpy(float)
    out = {"metric": metric, "cheap_score_pct": float(rank.iloc[-1]), "bucket": current_bucket,
           "bucket_label": f"第{current_bucket + 1}/{buckets}档（0最便宜）", "horizons": []}
    for spec in probability_cfg["horizons"]:
        h = int(spec["sessions"]); outcomes = []
        for i, row in val.iterrows():
            idx = row.get("exec_idx", np.nan)
            if pd.isna(idx) or int(idx) + h >= len(prices) or bucket_series[i] != current_bucket:
                continue
            entry = float(row["exec_close"]); exitp = float(prices[int(idx) + h])
            net = exitp / entry - 1.0 - cost
            outcomes.append((row["date"], net))
        n = len(outcomes); wins = sum(x[1] > 0 for x in outcomes); losses = sum(x[1] < 0 for x in outcomes); flat = n - wins - losses
        lo, hi = wilson_interval(wins, n)
        rets = np.array([x[1] for x in outcomes], dtype=float)
        out["horizons"].append({
            "label": spec["label"], "sessions": h, "n": n, "up": wins, "down": losses, "flat": flat,
            "p_up": wins / n if n else None, "p_down": losses / n if n else None, "p_flat": flat / n if n else None,
            "wilson95_low": lo if n else None, "wilson95_high": hi if n else None,
            "median_net_return": float(np.median(rets)) if n else None,
            "p10_net_return": float(np.quantile(rets, 0.10)) if n else None,
            "p90_net_return": float(np.quantile(rets, 0.90)) if n else None,
            "confidence": confidence_label(n), "first_signal": str(outcomes[0][0].date()) if n else None,
            "last_signal": str(outcomes[-1][0].date()) if n else None,
        })
    return out
