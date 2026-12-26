"""Lightweight integrity checks for the published ChiNext backtest outputs."""
from __future__ import annotations

import json
import math
import sys

import pandas as pd

import graham_backtest as gb


def main() -> None:
    price_px, px, val = gb.load_market_data("total")
    assert len(price_px) == 2668 and len(px) == 2668
    assert len(val) == 516 and str(val.date.iloc[0].date()) == "2016-12-26" and str(val.date.iloc[-1].date()) == "2026-12-25"
    assert int(val.exec_date.notna().sum()) == 515
    executable = val.loc[val.exec_date.notna()]
    assert (executable.exec_date > executable.date).all(), "execution must be strictly after signal"
    assert math.isclose(val.pe.iloc[-1], 25.4269, abs_tol=1e-8)
    assert math.isclose(val.pb.iloc[-1], 3.6463, abs_tol=1e-8)
    assert abs(val.implied_roe_pct.iloc[-1] - 14.34) < 0.01

    cases = [
        gb.Rule("PB", "pb", "low_cheap", 3.3, 7.0),
        gb.Rule("R", "graham_multiple", "low_cheap", 2.0, 4.05),
        gb.Rule("PE", "pe", "low_cheap", 28.5, 53.0),
        gb.Rule("GI", "graham_index", "high_cheap", 2.0, 1.05),
        gb.Rule("PE pct", "pe", "low_cheap", 30, 75, "percentile", 52),
        gb.Rule("strict", "graham_multiple", "low_cheap", 1.0, 10.0),
    ]
    summary = json.loads((gb.OUT / "summary.json").read_text(encoding="utf-8"))
    for rule in cases:
        targets = gb.targets_for(val, rule)
        quick = gb.quick_stats(val, targets, float(px.close.iloc[-1]))["terminal_multiple"] * gb.START_CASH
        curve, blotter = gb.daily_curve(px, val, targets)
        assert math.isclose(quick, float(curve.iloc[-1]), rel_tol=1e-11), (rule, quick, curve.iloc[-1])
        if blotter.empty:
            assert math.isclose(quick, gb.START_CASH)

    best = summary["best"]
    assert best["family"] == "PB only (raw)" and best["buy"] == 3.3 and best["sell"] == 7.0
    assert math.isclose(best["ending_value"], 522489.65, abs_tol=0.02)
    blotter = pd.read_csv(gb.OUT / "trades_best.csv", parse_dates=["date"])
    assert list(blotter.side) == ["BUY", "SELL", "BUY", "SELL"]
    assert list(blotter.date.dt.strftime("%Y-%m-%d")) == ["2018-10-30", "2020-06-23", "2024-01-30", "2026-06-23"]
    robust = json.loads((gb.OUT / "robustness_summary.json").read_text(encoding="utf-8"))
    assert robust["train_selected"]["test_multiple"] > 1.0
    print("OK: 516 weekly valuations, 515 executable signals, all executions use the next session or later.")
    print(f"OK: optimistic cross-check quick/full engine agrees; best terminal value={best['ending_value']:,.2f}")


if __name__ == "__main__":
    main()
