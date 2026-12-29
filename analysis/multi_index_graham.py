"""Apply the same Graham-style timing laboratory to CSI 300 and STAR 50.

Valuations: Danjuan public weekly PE-TTM / PB. Returns: official CSI total
return indices H00300 (CSI 300) and 000688CNY01 (STAR 50 TRI). Signals execute
at the next trading session's close with the same 5 bp one-way cost as the
ChiNext study. Raw-threshold candidate grids are calibrated to each index's
own observed valuation distribution; expanding-percentile rules are identical
across indices.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import graham_backtest as gb


ROOT = gb.ROOT
RAW = ROOT / "data" / "raw"
BASE_OUT = ROOT / "reports" / "multi_index_graham"

CONFIG = {
    "csi300": {
        "name": "沪深300", "price_code": "sh000300", "dj_code": "SH000300",
        "tri_code": "H00300", "tri_file": "csindex_h00300_daily.json",
        "start": "2016-12-27", "expected_weeks": 516,
    },
    "star50": {
        "name": "科创50", "price_code": "sh000688", "dj_code": "SH000688",
        "tri_code": "000688CNY01", "tri_file": "csindex_000688cny01_daily.json",
        "start": "2020-01-02", "expected_weeks": 361,
    },
}


def _dt(x) -> pd.Series:
    return pd.to_datetime(x).astype("datetime64[ns]")


def load_index(key: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    cfg = CONFIG[key]
    # Tencent supplies the actual trading calendar and price-index close used
    # in accounting identities. Official CSI price closes cross-check it.
    price_px = gb._load_tencent(cfg["price_code"])

    tri = pd.DataFrame(json.loads((RAW / cfg["tri_file"]).read_text(encoding="utf-8"))["data"])
    tri["date"] = pd.to_datetime(tri["tradeDate"], format="%Y%m%d").astype("datetime64[ns]")
    tri["close"] = pd.to_numeric(tri["close"], errors="coerce")
    tri = tri.drop_duplicates("date").set_index("date").sort_index()
    # The CSI feed includes a boundary/base-date row that is not a trading day.
    # Inner-align to the actual sessions so neither synthetic boundary can trade.
    px = tri.reindex(price_px.index)[["close"]].copy()
    px["open"] = price_px["open"]
    px["high"] = price_px["high"]
    px["low"] = price_px["low"]
    px["volume"] = price_px["volume"]
    if px[["close", "open"]].isna().any().any():
        raise ValueError(f"Missing official TRI closes for {key}")

    def leg(metric: str) -> pd.DataFrame:
        payload = json.loads((RAW / f"danjuan_{cfg['dj_code'].lower()}_{metric}.json").read_text(encoding="utf-8"))["data"]
        frame = pd.DataFrame(payload[f"index_eva_{metric}_growths"])
        frame["date"] = (pd.to_datetime(frame["ts"], unit="ms", utc=True)
                         .dt.tz_convert("Asia/Shanghai").dt.tz_localize(None).dt.normalize().astype("datetime64[ns]"))
        return frame[["date", metric]]

    val = leg("pe").merge(leg("pb"), on="date", validate="one_to_one")
    for col in ["pe", "pb"]:
        val[col] = pd.to_numeric(val[col], errors="coerce")
    bonds = pd.DataFrame(json.loads((RAW / "eastmoney_cn_bond_yield.json").read_text(encoding="utf-8"))["rows"])
    bonds["date"] = _dt(bonds["date"])
    bonds = bonds.set_index("date").sort_index()
    bonds["cn_10y"] = pd.to_numeric(bonds["cn_10y"], errors="coerce").where(lambda x: x > 0)
    val = pd.merge_asof(val.sort_values("date"), price_px[["close"]], left_on="date", right_index=True,
                        direction="backward", allow_exact_matches=True).reset_index(drop=True)
    val = pd.merge_asof(val, bonds[["cn_10y"]], left_on="date", right_index=True,
                        direction="backward", allow_exact_matches=True)
    # expected_weeks is the frozen research minimum, not an upper bound: live
    # weekly feeds grow by one row each week. Requiring exact equality broke
    # the first daily report after the 516th observation was appended.
    if len(val) < cfg["expected_weeks"] or val[["pe", "pb", "close", "cn_10y"]].isna().any().any():
        raise ValueError(f"Unexpected valuation input shape for {key}")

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
    exec_idx = np.searchsorted(trading_dates, val["date"].to_numpy(), side="right")
    val["exec_idx"] = exec_idx
    val["exec_date"] = pd.NaT
    ok = exec_idx < len(px)
    val.loc[ok, "exec_date"] = trading_dates[exec_idx[ok]]
    val["exec_close"] = np.nan
    val.loc[ok, "exec_close"] = px["close"].to_numpy()[exec_idx[ok]]
    return price_px, px, val


def candidate_rules(val: pd.DataFrame) -> list[gb.Rule]:
    """Data-calibrated raw thresholds + the same expanding-rank grids."""
    rules: list[gb.Rule] = []
    # Thresholds are sample quantiles.  This keeps candidate density comparable
    # even though e.g. STAR 50's PE range is roughly thirty times CSI 300's.
    low_buy_q = [0, 0.5, 1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12.5, 15, 17.5, 20, 22.5, 25, 27.5, 30]
    low_sell_q = [60, 62.5, 65, 67.5, 70, 72.5, 75, 77.5, 80, 82.5, 85, 87.5, 90, 92.5, 95, 97.5, 98.5, 99, 99.5, 100]
    for metric, family in [("graham_multiple", "Graham Number multiple (raw)"), ("pe", "PE-TTM only (raw)"), ("pb", "PB only (raw)")]:
        buys = np.unique(np.quantile(val[metric], np.array(low_buy_q) / 100.0))
        sells = np.unique(np.quantile(val[metric], np.array(low_sell_q) / 100.0))
        for b in buys:
            for s in sells:
                if s > b:
                    rules.append(gb.Rule(family, metric, "low_cheap", float(b), float(s)))

    # GI is high-cheap: buy after it rises into the cheap tail, sell after it
    # mean-reverts down. Quantile grids cover economically relevant regions.
    gi_buy_q = [55, 60, 62.5, 65, 67.5, 70, 72.5, 75, 77.5, 80, 82.5, 85, 87.5, 90, 92.5, 95, 97.5, 99, 100]
    gi_sell_q = [0, 2.5, 5, 7.5, 10, 12.5, 15, 17.5, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70]
    buys = np.unique(np.quantile(val["graham_index"], np.array(gi_buy_q) / 100.0))
    sells = np.unique(np.quantile(val["graham_index"], np.array(gi_sell_q) / 100.0))
    for b in buys:
        for s in sells:
            if b > s:
                rules.append(gb.Rule("Graham index (raw)", "graham_index", "high_cheap", float(b), float(s)))

    # Identical expanding-percentile candidate grids to the ChiNext report.
    qs = np.arange(5.0, 51.0, 2.5)
    highs = np.arange(55.0, 96.0, 2.5)
    for metric, family in [("graham_multiple", "Graham Number percentile"), ("pe", "PE percentile"), ("pb", "PB percentile")]:
        for b in qs:
            for s in highs:
                if s >= b + 15:
                    rules.append(gb.Rule(family, metric, "low_cheap", float(b), float(s), "percentile", 52))
    for b in highs:
        for s in qs:
            if b >= s + 15:
                rules.append(gb.Rule("Graham index percentile", "graham_index", "high_cheap", float(b), float(s), "percentile", 52))
    return rules


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("index", choices=list(CONFIG))
    ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args()
    key = args.index
    cfg = CONFIG[key]
    out = BASE_OUT / key
    out.mkdir(parents=True, exist_ok=True)
    price_px, px, val = load_index(key)
    val.to_csv(out / "weekly_valuation_features.csv", index=False, encoding="utf-8-sig")
    # Benchmark.
    bh_curve, bh_blotter = gb.daily_curve(px, val, np.ones(len(val), dtype=np.int8))
    bench = gb.metrics(bh_curve, bh_blotter)
    bench["calendar_exposure"] = 1.0
    bench["label"] = f"Buy and hold ({cfg['tri_code']} total return)"
    bh_curve.to_frame().to_csv(out / "equity_buy_hold.csv", encoding="utf-8-sig")

    rules = candidate_rules(val)
    print(f"{cfg['name']}: {len(val)} weekly valuations, {int(val.exec_date.notna().sum())} executable signals, {len(rules)} candidates")
    rows = [gb.evaluate_rule(px, val, rule) | {"rule_idx": i} for i, rule in enumerate(rules)]
    grid = pd.DataFrame(rows).sort_values(["terminal_multiple", "orders"], ascending=[False, True]).reset_index(drop=True)
    grid.to_csv(out / "grid_results.csv", index=False, encoding="utf-8-sig")

    best_by_family: list[dict] = []
    for fam, grp in grid.groupby("family", sort=False):
        row = grp.iloc[0].to_dict()
        rule = gb.Rule(fam, row["metric"], row["direction"], row["buy"], row["sell"], row["mode"], row["min_obs"])
        best_by_family.append(gb.evaluate_rule(px, val, rule, detailed=True))
    # Overall top paths. Rebuild from stored numeric parameters.
    top_rows = []
    for _, row in grid.head(args.top).iterrows():
        rule = gb.Rule(row["family"], row["metric"], row["direction"], row["buy"], row["sell"], row["mode"], int(row["min_obs"]))
        top_rows.append(gb.evaluate_rule(px, val, rule, detailed=True))
    pd.DataFrame(top_rows).to_csv(out / "top_detailed.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(best_by_family).to_csv(out / "best_by_family.csv", index=False, encoding="utf-8-sig")
    best = top_rows[0]
    best_rule = gb.Rule(best["family"], best["metric"], best["direction"], best["buy"], best["sell"], best["mode"], int(best["min_obs"]))
    best_curve, best_blotter = gb.daily_curve(px, val, gb.targets_for(val, best_rule))
    best_curve.to_frame().to_csv(out / "equity_best.csv", encoding="utf-8-sig")
    best_blotter.to_csv(out / "trades_best.csv", index=False, encoding="utf-8-sig")

    latest = val.iloc[-1]
    summary = {
        "index": key, "name": cfg["name"], "price_code": cfg["price_code"], "total_return_code": cfg["tri_code"],
        "generated_at": datetime.now(timezone.utc).isoformat(), "valuation_start": str(val.date.iloc[0].date()),
        "valuation_end": str(val.date.iloc[-1].date()), "weeks": len(val), "candidate_count": len(rules),
        "latest": {c: float(latest[c]) for c in ["pe", "pb", "graham_multiple", "graham_index", "implied_roe_pct", "cn_10y"]},
        "benchmark": bench, "best": best, "best_by_family": best_by_family,
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=lambda z: None), encoding="utf-8")
    show = ["family", "mode", "buy", "sell", "terminal_multiple", "orders", "cagr", "max_drawdown", "round_trips", "calendar_exposure"]
    print(f"Benchmark {cfg['tri_code']}: {bench['ending_value']:,.0f}, CAGR {bench['cagr']:.2%}, MDD {bench['max_drawdown']:.2%}")
    print("\nBEST BY FAMILY")
    print(pd.DataFrame(best_by_family)[show].to_string(index=False))
    print("\nTOP 10")
    print(pd.DataFrame(top_rows).head(10)[show].to_string(index=False))


if __name__ == "__main__":
    main()
