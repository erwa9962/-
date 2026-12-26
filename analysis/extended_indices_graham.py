"""Same Graham-style backtest on HK Connect Technology, dividend, consumer and healthcare indices."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import graham_backtest as gb
import multi_index_graham as mg


RAW = gb.ROOT / "data" / "raw"
OUT_BASE = gb.ROOT / "reports" / "extended_indices_graham"

# Three A-share candidates use the proven Danjuan + official CSI TRI loader.
mg.CONFIG.update({
    "dividend": {"name": "中证红利", "price_code": "sh000922", "dj_code": "SH000922", "tri_code": "H00922",
                 "tri_file": "csindex_h00922_daily.json", "start": "2016-12-27", "expected_weeks": 516},
    "consumer": {"name": "中证主要消费", "price_code": "sh000932", "dj_code": "SH000932", "tri_code": "H00932",
                 "tri_file": "csindex_h00932_daily.json", "start": "2016-12-27", "expected_weeks": 516},
    "healthcare": {"name": "中证全指医药", "price_code": "sh000991", "dj_code": "SH000991", "tri_code": "H00991",
                   "tri_file": "csindex_h00991_daily.json", "start": "2016-12-27", "expected_weeks": 516},
})

HK_CFG = {"name": "中证港股通科技", "price_code": "931573", "tri_code": "931573HKD01",
          "valuation_code": "931573", "start": "2021-11-22"}


def load_hktech() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Official CSI HK price/TRI + weekly sample of third-party daily PE/PB.

    xushilu's endpoint exposes 1,598 daily observations beginning 2021-11-19.
    Early observations carry one decimal; we sample the last available value of
    each ISO week, yielding 267 weekly signals. Its 2026-01-30 PE/PB (25.5x /
    3.59x) cross-checks exactly with a public fund-manager Wind citation.
    """
    price = pd.DataFrame(json.loads((RAW / "csindex_931573_daily.json").read_text(encoding="utf-8"))["data"])
    tri = pd.DataFrame(json.loads((RAW / "csindex_931573hkd01_daily.json").read_text(encoding="utf-8"))["data"])
    for frame in [price, tri]:
        frame["date"] = pd.to_datetime(frame["tradeDate"], format="%Y%m%d").astype("datetime64[ns]")
        frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
    price = price.sort_values("date").set_index("date")
    tri = tri.sort_values("date").set_index("date")
    # Official close-only TRI; derive OHLC-like columns only for engine compatibility.
    px = pd.DataFrame(index=price.index)
    px["close"] = tri["close"].reindex(px.index)
    px["open"] = px["close"]; px["high"] = px["close"]; px["low"] = px["close"]
    px["volume"] = price["tradingVol"].reindex(px.index).fillna(0)
    if px["close"].isna().any():
        raise ValueError("Missing official HK Tech TRI sessions")

    def metric(name: str) -> pd.DataFrame:
        obj = json.loads((RAW / f"xushilu_931573_{name}_10y.json").read_text(encoding="utf-8"))["data"]["series"]
        f = pd.DataFrame(obj)
        f["date"] = pd.to_datetime(f["trade_date"]).astype("datetime64[ns]")
        return f[["date", "value"]].rename(columns={"value": name})

    daily = metric("pe_ttm").rename(columns={"pe_ttm": "pe"}).merge(
        metric("pb").rename(columns={"pb": "pb"}), on="date", validate="one_to_one")
    daily["week"] = daily["date"].dt.to_period("W-FRI")
    val = daily.sort_values("date").groupby("week", as_index=False).tail(1).drop(columns="week").sort_values("date").reset_index(drop=True)

    bonds = pd.DataFrame(json.loads((RAW / "eastmoney_cn_bond_yield.json").read_text(encoding="utf-8"))["rows"])
    bonds["date"] = pd.to_datetime(bonds["date"]).astype("datetime64[ns]")
    bonds = bonds.set_index("date").sort_index()
    # The vendor table contains holiday rows with null yield. Carry the last
    # published yield forward before the as-of join (signal stamps may be Sun).
    bonds["cn_10y"] = pd.to_numeric(bonds["cn_10y"], errors="coerce").where(lambda x: x > 0).ffill()
    val = pd.merge_asof(val, price[["close"]].reset_index(), on="date", direction="backward", allow_exact_matches=True)
    val = pd.merge_asof(val, bonds[["cn_10y"]], left_on="date", right_index=True, direction="backward", allow_exact_matches=True)
    if val[["pe", "pb", "close", "cn_10y"]].isna().any().any():
        raise ValueError("Missing HK inputs after alignment")
    # Accounting uses the HKD price index close. Returns use HKD total-return index.
    val["eps_ttm"] = val["close"] / val["pe"]
    val["bps"] = val["close"] / val["pb"]
    val["graham_number"] = np.sqrt(22.5 * val["eps_ttm"] * val["bps"])
    val["price_to_graham"] = val["close"] / val["graham_number"]
    val["graham_multiple"] = np.sqrt(val["pe"] * val["pb"] / 22.5)
    val["earnings_yield_pct"] = 100.0 / val["pe"]
    val["graham_index"] = val["earnings_yield_pct"] / val["cn_10y"]
    val["implied_roe_pct"] = val["pb"] / val["pe"] * 100.0
    for col in ["pe", "pb", "graham_multiple", "graham_index"]:
        vals = val[col].to_numpy(float)
        val[col + "_pct"] = [100.0 * np.count_nonzero(vals[: i + 1] <= x) / (i + 1) for i, x in enumerate(vals)]
    val["history_count"] = np.arange(1, len(val) + 1)
    trading_dates = px.index.to_numpy()
    idx = np.searchsorted(trading_dates, val["date"].to_numpy(), side="right")
    val["exec_idx"] = idx
    val["exec_date"] = pd.NaT
    ok = idx < len(px)
    val.loc[ok, "exec_date"] = trading_dates[idx[ok]]
    val["exec_close"] = np.nan
    val.loc[ok, "exec_close"] = px["close"].to_numpy()[idx[ok]]
    return price.reset_index(), px, val


def load(key: str):
    return load_hktech() if key == "hktech" else mg.load_index(key)


def run(key: str, top: int = 20) -> None:
    cfg = HK_CFG if key == "hktech" else mg.CONFIG[key]
    out = OUT_BASE / key
    out.mkdir(parents=True, exist_ok=True)
    price_px, px, val = load(key)
    val.to_csv(out / "weekly_valuation_features.csv", index=False, encoding="utf-8-sig")
    bh_curve, bh_blotter = gb.daily_curve(px, val, np.ones(len(val), dtype=np.int8))
    bench = gb.metrics(bh_curve, bh_blotter); bench["calendar_exposure"] = 1.0
    bench["label"] = f"Buy and hold ({cfg['tri_code']} total return)"
    bh_curve.to_frame().to_csv(out / "equity_buy_hold.csv", encoding="utf-8-sig")
    rules = mg.candidate_rules(val)
    print(f"{cfg['name']}: {len(val)} weekly valuations, {int(val.exec_date.notna().sum())} executable signals, {len(rules)} candidates")
    rows = [gb.evaluate_rule(px, val, r) | {"rule_idx": i} for i, r in enumerate(rules)]
    grid = pd.DataFrame(rows).sort_values(["terminal_multiple", "orders"], ascending=[False, True]).reset_index(drop=True)
    grid.to_csv(out / "grid_results.csv", index=False, encoding="utf-8-sig")
    best_family = []
    for fam, grp in grid.groupby("family", sort=False):
        z = grp.iloc[0].to_dict(); r = gb.Rule(fam, z["metric"], z["direction"], z["buy"], z["sell"], z["mode"], int(z["min_obs"]))
        best_family.append(gb.evaluate_rule(px, val, r, detailed=True))
    top_rows = []
    for _, z in grid.head(top).iterrows():
        r = gb.Rule(z["family"], z["metric"], z["direction"], z["buy"], z["sell"], z["mode"], int(z["min_obs"]))
        top_rows.append(gb.evaluate_rule(px, val, r, detailed=True))
    pd.DataFrame(best_family).to_csv(out / "best_by_family.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(top_rows).to_csv(out / "top_detailed.csv", index=False, encoding="utf-8-sig")
    best = top_rows[0]; br = gb.Rule(best["family"], best["metric"], best["direction"], best["buy"], best["sell"], best["mode"], int(best["min_obs"]))
    curve, trades = gb.daily_curve(px, val, gb.targets_for(val, br))
    curve.to_frame().to_csv(out / "equity_best.csv", encoding="utf-8-sig"); trades.to_csv(out / "trades_best.csv", index=False, encoding="utf-8-sig")
    latest = val.iloc[-1]
    summary = {"index": key, "name": cfg["name"], "price_code": cfg["price_code"], "total_return_code": cfg["tri_code"],
               "valuation_start": str(val.date.iloc[0].date()), "valuation_end": str(val.date.iloc[-1].date()), "weeks": len(val),
               "candidate_count": len(rules), "generated_at": datetime.now(timezone.utc).isoformat(),
               "latest": {c: float(latest[c]) for c in ["pe", "pb", "graham_multiple", "graham_index", "implied_roe_pct", "cn_10y"]},
               "benchmark": bench, "best": best, "best_by_family": best_family}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=lambda z: None), encoding="utf-8")
    show = ["family", "mode", "buy", "sell", "terminal_multiple", "orders", "cagr", "max_drawdown", "round_trips", "calendar_exposure"]
    print(f"Benchmark: {bench['ending_value']:,.0f}, CAGR {bench['cagr']:.2%}, MDD {bench['max_drawdown']:.2%}")
    print(pd.DataFrame(best_family)[show].to_string(index=False)); print("\nTOP 8\n", pd.DataFrame(top_rows).head(8)[show].to_string(index=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("index", choices=["hktech", "dividend", "consumer", "healthcare"]); ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args(); run(args.index, args.top)
