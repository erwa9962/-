"""Parameter-neighbour and chronological out-of-sample checks.

The full-sample grid in ``graham_backtest.py`` answers a descriptive question:
which fixed rule would have made the most money over these ten years?  This
script asks whether that search generalises: parameters are chosen using only
2016-12-27..2022-12-30 and then applied, with cash reset to 100,000, from
2023-01-03..2026-12-25.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

import graham_backtest as gb


OUT = gb.ROOT / "reports" / "graham_chinext"


def window_result(exec_dates: pd.Series, targets: np.ndarray, prices: np.ndarray,
                  px: pd.DataFrame, start: str, end: str, cost: float = gb.COST_ONE_WAY) -> tuple[float, int]:
    """Terminal multiple/order count for a cash-reset window (vector-light)."""
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    mask = exec_dates.notna().to_numpy() & (exec_dates.to_numpy() >= start_ts.to_datetime64()) & (exec_dates.to_numpy() <= end_ts.to_datetime64())
    tt = targets[mask]
    pp = prices[mask]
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
    _, px, val = gb.load_market_data("total")
    full_grid = pd.read_csv(OUT / "grid_results.csv")
    rules = gb.candidate_rules(val)
    if len(rules) != len(full_grid):
        raise RuntimeError(f"Rule/grid mismatch: {len(rules)} vs {len(full_grid)}")
    exec_dates = val["exec_date"].reset_index(drop=True)
    exec_prices = val["exec_close"].to_numpy(dtype=float)
    rows: list[dict] = []
    for i, r in enumerate(rules):
        targets = gb.targets_for(val, r)
        train, train_orders = window_result(exec_dates, targets, exec_prices, px, "2016-12-27", "2022-12-30")
        test, test_orders = window_result(exec_dates, targets, exec_prices, px, "2023-01-03", "2026-12-25")
        rows.append({"rule_idx": i, **{k: getattr(r, k) for k in ("family", "metric", "direction", "mode", "buy", "sell", "min_obs")},
                     "train_multiple": train, "train_orders": train_orders, "test_multiple": test, "test_orders": test_orders})
    split = pd.DataFrame(rows)
    split = split.merge(full_grid[["rule_idx", "terminal_multiple"]].rename(columns={"terminal_multiple": "full_multiple"}), on="rule_idx", how="left")
    split.to_csv(OUT / "train_test_results.csv", index=False, encoding="utf-8-sig")

    for label, start, end in [("train", "2016-12-27", "2022-12-30"), ("test", "2023-01-03", "2026-12-25")]:
        s = px.loc[start:end, "close"]
        print(f"{label} benchmark: {s.iloc[-1] / s.iloc[0] * (1-gb.COST_ONE_WAY)**2:.4f}x")

    train_best = split.sort_values(["train_multiple", "rule_idx"], ascending=[False, True]).iloc[0].to_dict()
    print("\nSelected only on train:", {k: train_best[k] for k in ["family", "mode", "buy", "sell", "train_multiple", "train_orders", "test_multiple", "test_orders"]})
    print("OLS full-sample winner:", split[(split.metric == "pb") & (split["mode"] == "raw") & (split.buy == 3.3) & (split.sell == 7.0)].to_dict("records")[0])

    fam_train = split.sort_values(["train_multiple", "rule_idx"], ascending=[False, True]).groupby("family", sort=False).head(1)
    print("\nBest train rule within each family, evaluated on holdout")
    print(fam_train[["family", "mode", "buy", "sell", "train_multiple", "train_orders", "test_multiple", "test_orders"]].to_string(index=False))

    summary = {
        "split": {"train": ["2016-12-27", "2022-12-30"], "test": ["2023-01-03", "2026-12-25"]},
        "train_selected": train_best,
        "family_robustness": {
            str(fam): {"train_median": float(g.train_multiple.median()), "test_median": float(g.test_multiple.median()),
                       "test_share_beating_cash": float((g.test_multiple > 1.0).mean())}
            for fam, g in split.groupby("family")
        },
    }
    (OUT / "robustness_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
