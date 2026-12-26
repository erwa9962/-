"""ChiNext 399006: monthly valuation indicators from launch through 2026.

Why monthly: Legulegu's public index-basic series for 399006 starts 2010-06-30
and contains 199 month-end observations (overall-method addTtmPe and addPb).
Returns use the full daily total-return index 399606 from Tencent; signals at a
month-end close execute at the next trading session's close.
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

import graham_backtest as gb
import multi_index_graham as mg


ROOT = gb.ROOT; RAW = gb.RAW; OUT = ROOT / "reports" / "chinext_full_history"


def load_history() -> tuple[pd.DataFrame, pd.DataFrame]:
    pe = pd.DataFrame(json.loads((RAW / "legulegu_399006_index-basic-pe.json").read_text(encoding="utf-8"))["data"])
    pb = pd.DataFrame(json.loads((RAW / "legulegu_399006_index-basic-pb.json").read_text(encoding="utf-8"))["data"])
    for f in [pe, pb]:
        f["date"] = pd.to_datetime(f["date"]).astype("datetime64[ns]")
    val = pe[["date", "close", "addTtmPe", "ttmPe", "middleTtmPe"]].rename(columns={"addTtmPe": "pe"}).merge(
        pb[["date", "addPb", "pb", "middlePb"]].rename(columns={"addPb": "pb_weighted", "pb": "pb_equal"}), on="date", validate="one_to_one")
    # PB overall-method column is addPb; after merge it is renamed explicitly.
    val["pb"] = val["pb_weighted"]
    val["close"] = pd.to_numeric(val["close"], errors="coerce")
    for c in ["pe", "pb", "pb_equal", "ttmPe", "middleTtmPe", "middlePb"]: val[c] = pd.to_numeric(val[c], errors="coerce")
    bonds = pd.DataFrame(json.loads((RAW / "eastmoney_cn_bond_yield.json").read_text(encoding="utf-8"))["rows"])
    bonds["date"] = pd.to_datetime(bonds["date"]).astype("datetime64[ns]"); bonds["cn_10y"] = pd.to_numeric(bonds["cn_10y"], errors="coerce")
    bonds = bonds.set_index("date").sort_index()[["cn_10y"]]
    val = pd.merge_asof(val.sort_values("date").reset_index(drop=True), bonds, left_on="date", right_index=True, direction="backward", allow_exact_matches=True)
    px = gb._load_tencent("sz399606")[["open", "close", "high", "low", "volume"]].copy()
    if len(val) != 199 or val.date.iloc[0] != pd.Timestamp("2010-06-30") or val.date.iloc[-1] != pd.Timestamp("2026-12-25"):
        raise ValueError("Unexpected full-history shape/date range")
    if val[["pe", "pb", "close", "cn_10y"]].isna().any().any() or (val[["pe", "pb"]] <= 0).any().any(): raise ValueError("Invalid valuation data")

    val["eps_ttm"] = val.close / val.pe; val["bps"] = val.close / val.pb
    val["graham_number"] = np.sqrt(22.5 * val.eps_ttm * val.bps); val["price_to_graham"] = val.close / val.graham_number
    val["graham_multiple"] = np.sqrt(val.pe * val.pb / 22.5); val["earnings_yield_pct"] = 100.0 / val.pe
    val["graham_index"] = val.earnings_yield_pct / val.cn_10y; val["implied_roe_pct"] = val.pb / val.pe * 100.0
    for col in ["pe", "pb", "graham_multiple", "graham_index"]:
        vals = val[col].to_numpy(float); val[col + "_pct"] = [100.0 * np.count_nonzero(vals[: i + 1] <= x) / (i + 1) for i, x in enumerate(vals)]
    val["history_count"] = np.arange(1, len(val) + 1)
    td = px.index.to_numpy(); idx = np.searchsorted(td, val.date.to_numpy(), side="right")
    val["exec_idx"] = idx; val["exec_date"] = pd.NaT; ok = idx < len(px); val.loc[ok, "exec_date"] = td[idx[ok]]
    val["exec_close"] = np.nan; val.loc[ok, "exec_close"] = px.close.to_numpy()[idx[ok]]
    return px, val


def fast_trade_stats(val: pd.DataFrame, targets: np.ndarray, final_price: float, cost: float = gb.COST_ONE_WAY) -> dict:
    ok = val.exec_date.notna().to_numpy(); tt = targets[ok]; pp = val.loc[ok, "exec_close"].to_numpy(float)
    wealth, held, orders, entry, wins, losses, forced = 1.0, 0, 0, 1.0, 0, 0, 0
    signal_wins = signal_losses = 0; returns = []
    for i, new in enumerate(tt):
        new = int(new)
        if i > 0 and held: wealth *= pp[i] / pp[i - 1]
        if new != held:
            if new == 1:
                wealth *= 1 - cost; entry = wealth; held = 1; orders += 1
            else:
                wealth *= 1 - cost; r = wealth / entry - 1; returns.append(r); held = 0; orders += 1
                if r > 0: wins += 1; signal_wins += 1
                else: losses += 1; signal_losses += 1
    if held:
        wealth *= final_price / pp[-1] * (1 - cost); r = wealth / entry - 1; returns.append(r); forced = 1; orders += 1
        if r > 0: wins += 1
        else: losses += 1
    return {"terminal_multiple": wealth, "round_trips": wins + losses, "wins": wins, "losses": losses,
            "signal_sells": signal_wins + signal_losses, "signal_wins": signal_wins, "signal_losses": signal_losses,
            "win_rate": wins / (wins + losses) if wins + losses else np.nan, "forced_close": forced, "orders": orders,
            "worst_trade": min(returns) if returns else np.nan, "best_trade": max(returns) if returns else np.nan}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True); px, val = load_history()
    val.to_csv(OUT / "monthly_valuation_features.csv", index=False, encoding="utf-8-sig")
    px.to_csv(OUT / "daily_total_return_399606.csv", encoding="utf-8-sig")
    final_price = float(px.close.iloc[-1]); bench_curve, bench_blotter = gb.daily_curve(px, val, np.ones(len(val), dtype=np.int8)); bench = gb.metrics(bench_curve, bench_blotter); bench["calendar_exposure"] = 1.0
    bench_curve.to_frame().to_csv(OUT / "equity_buy_hold.csv", encoding="utf-8-sig")
    rules = mg.candidate_rules(val); rows = []
    for i, r in enumerate(rules):
        targets = gb.targets_for(val, r); q = fast_trade_stats(val, targets, final_price)
        rows.append(asdict(r) | q | {"rule_idx": i, "indicator": {"pe": "PE-TTM", "pb": "PB", "graham_multiple": "R", "graham_index": "GI"}[r.metric]})
    grid = pd.DataFrame(rows); grid.to_csv(OUT / "all_rules.csv", index=False, encoding="utf-8-sig")

    picks: list[dict] = []; max_count: list[dict] = []
    for indicator in ["PE-TTM", "PB", "R", "GI"]:
        g = grid[grid.indicator == indicator].sort_values(["terminal_multiple", "wins", "rule_idx"], ascending=[False, False, True])
        picks.append(g.iloc[0].to_dict())
        # Most winning round trips while still ending with a positive total profit.
        h = grid[(grid.indicator == indicator) & (grid.terminal_multiple > 1.0)].sort_values(["wins", "terminal_multiple", "win_rate", "rule_idx"], ascending=[False, False, False, True])
        max_count.append(h.iloc[0].to_dict())

    def detailed(row: dict) -> dict:
        r = gb.Rule(row["family"], row["metric"], row["direction"], row["buy"], row["sell"], row["mode"], int(row["min_obs"])); t = gb.targets_for(val, r); curve, blot = gb.daily_curve(px, val, t); m = gb.metrics(curve, blot)
        return m | {k: row[k] for k in ["indicator", "family", "mode", "buy", "sell", "terminal_multiple", "wins", "losses", "round_trips", "signal_wins", "signal_losses", "win_rate", "forced_close"]}
    profit_detail = [detailed(r) for r in picks]; count_detail = [detailed(r) for r in max_count]
    pd.DataFrame(profit_detail).to_csv(OUT / "best_profit_by_indicator.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(count_detail).to_csv(OUT / "most_wins_by_indicator.csv", index=False, encoding="utf-8-sig")
    # Save trade blotters for the winner-by-profit and winner-by-count.
    for tag, rows_ in [("profit", picks), ("count", max_count)]:
        best = rows_[0]; r = gb.Rule(best["family"], best["metric"], best["direction"], best["buy"], best["sell"], best["mode"], int(best["min_obs"])); curve, blot = gb.daily_curve(px, val, gb.targets_for(val, r)); prefix = f"{tag}_" + best["indicator"].replace("-TTM", "").lower(); curve.to_frame().to_csv(OUT / f"equity_{prefix}.csv", encoding="utf-8-sig"); blot.to_csv(OUT / f"trades_{prefix}.csv", index=False, encoding="utf-8-sig")
        # Retain every indicator's trade list for both objectives.
        for row in rows_:
            rr = gb.Rule(row["family"], row["metric"], row["direction"], row["buy"], row["sell"], row["mode"], int(row["min_obs"])); c, b = gb.daily_curve(px, val, gb.targets_for(val, rr));
            if not np.isclose(c.iloc[-1] / 100000.0, row["terminal_multiple"], rtol=1e-9):
                raise AssertionError(f"trade replay mismatch: {tag} {row['indicator']} {c.iloc[-1]/100000.0} vs {row['terminal_multiple']}")
            b.to_csv(OUT / f"trades_{tag}_{row['indicator'].replace('-TTM','').lower()}.csv", index=False, encoding="utf-8-sig")
    summary = {"benchmark": bench, "observations": len(val), "start": str(val.date.iloc[0].date()), "end": str(val.date.iloc[-1].date()), "candidate_count": len(rules), "latest": {c: float(val[c].iloc[-1]) for c in ["close", "pe", "pb", "graham_multiple", "graham_index", "implied_roe_pct"]}, "best_profit": profit_detail, "most_wins": count_detail}
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=lambda z: None), encoding="utf-8")
    print(f"months={len(val)} period={val.date.iloc[0].date()}..{val.date.iloc[-1].date()} rules={len(rules)} benchmark={bench['ending_value']:,.0f} CAGR={bench['cagr']:.2%} MDD={bench['max_drawdown']:.2%}")
    show = ["indicator", "family", "mode", "buy", "sell", "ending_value", "cagr", "max_drawdown", "wins", "losses", "round_trips", "win_rate", "signal_wins", "signal_losses"]
    print("\nMOST PROFIT"); print(pd.DataFrame(profit_detail)[show].round(4).to_string(index=False)); print("\nMOST WINS (terminal>1)"); print(pd.DataFrame(count_detail)[show].round(4).to_string(index=False))


if __name__ == "__main__": main()
