"""Chronological holdout checks for CSI 300 / STAR 50 rule grids.

Candidate raw thresholds are derived *only* from the training period's
valuation quantiles.  The best training rule is then fixed and applied to the
later holdout with cash reset to 100,000. This is deliberately stricter than
selecting thresholds from the full history.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import graham_backtest as gb
import multi_index_graham as mg


def window_result(exec_dates: pd.Series, targets: np.ndarray, exec_prices: np.ndarray,
                  px: pd.DataFrame, start: str, end: str, cost: float = gb.COST_ONE_WAY) -> tuple[float, int]:
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    mask = (exec_dates.notna().to_numpy() & (exec_dates.to_numpy() >= start_ts.to_datetime64())
            & (exec_dates.to_numpy() <= end_ts.to_datetime64()))
    tt, pp = targets[mask], exec_prices[mask]
    if len(tt) == 0:
        return 1.0, 0
    final_price = float(px.loc[:end_ts, "close"].iloc[-1])
    wealth, held, orders = 1.0, 0, 0
    for i in range(len(tt)):
        if i > 0 and held:
            wealth *= pp[i] / pp[i - 1]
        new = int(tt[i])
        if new != held:
            wealth *= 1.0 - cost
            held, orders = new, orders + 1
    if held:
        wealth *= final_price / pp[-1] * (1.0 - cost)
        orders += 1
    return wealth, orders


def main() -> None:
    for key in mg.CONFIG:
        cfg = mg.CONFIG[key]
        out = mg.BASE_OUT / key
        _, px, val = mg.load_index(key)
        train_start, train_end = cfg["start"], "2022-12-30"
        test_start, test_end = "2023-01-03", "2026-12-25"
        train_val = val.loc[val.date <= pd.Timestamp(train_end)].copy().reset_index(drop=True)
        # Quantile rules are learned only from train_val. Expanding-rank
        # thresholds are fixed percentages and use only past observations.
        rules = mg.candidate_rules(train_val)
        ed, ep = val.exec_date.reset_index(drop=True), val.exec_close.to_numpy(float)
        rows = []
        for i, r in enumerate(rules):
            targets = gb.targets_for(val, r)
            tr, tro = window_result(ed, targets, ep, px, train_start, train_end)
            te, teo = window_result(ed, targets, ep, px, test_start, test_end)
            rows.append({"rule_idx": i, "family": r.family, "metric": r.metric, "direction": r.direction,
                         "mode": r.mode, "buy": r.buy, "sell": r.sell, "train_multiple": tr,
                         "train_orders": tro, "test_multiple": te, "test_orders": teo})
        split = pd.DataFrame(rows)
        split.to_csv(out / "train_test_results.csv", index=False, encoding="utf-8-sig")
        s_tr = px.loc[train_start:train_end, "close"]; s_te = px.loc[test_start:test_end, "close"]
        bench_tr = float(s_tr.iloc[-1] / s_tr.iloc[0]) * (1 - gb.COST_ONE_WAY) ** 2
        bench_te = float(s_te.iloc[-1] / s_te.iloc[0]) * (1 - gb.COST_ONE_WAY) ** 2
        best_tr = split.sort_values(["train_multiple", "train_orders", "rule_idx"], ascending=[False, True, True]).iloc[0].to_dict()
        fam_best = split.sort_values(["train_multiple", "train_orders", "rule_idx"], ascending=[False, True, True]).groupby("family", sort=False).head(1)
        summary = {"train": [train_start, train_end], "test": [test_start, test_end],
                   "train_weeks": len(train_val), "candidate_count": len(rules),
                   "benchmark_train": bench_tr, "benchmark_test": bench_te, "train_selected": best_tr,
                   "family_best": fam_best.to_dict("records")}
        (out / "robustness_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=lambda x: None), encoding="utf-8")
        print(f"\n== {cfg['name']} == train weeks={len(train_val)} candidates={len(rules)}")
        print(f"Benchmarks train {train_start}..{train_end}: {bench_tr:.4f}x | test {test_start}..{test_end}: {bench_te:.4f}x")
        print("Train-selected overall:", {k: best_tr[k] for k in ["family", "mode", "buy", "sell", "train_multiple", "train_orders", "test_multiple", "test_orders"]})
        print(fam_best[["family", "mode", "buy", "sell", "train_multiple", "train_orders", "test_multiple", "test_orders"]].to_string(index=False))


if __name__ == "__main__":
    main()
