"""Launch-to-now monthly valuation study for the rest of the watchlist.

CSI 300 / dividend / consumer staples / all-share healthcare use Legulegu's
overall-method month-end addTtmPe and addPb from 2005. STAR 50 uses Danjuan's
weekly history from launch aggregated to month-end; HK Connect Technology uses
xushilu daily history from 2021-11 aggregated to month-end. Return vehicles
are official CSI total-return indices (STAR/HK price series only define dates).
"""
from __future__ import annotations

import json
from dataclasses import asdict

import numpy as np
import pandas as pd

import graham_backtest as gb
import multi_index_graham as mg
import extended_indices_graham as ex
from chinext_full_history import fast_trade_stats


ROOT = gb.ROOT; RAW = gb.RAW; OUT_BASE = ROOT / "reports" / "all_indices_full_history"
LEGU = {
    "csi300": {"name": "沪深300", "tri": "csindex_h00300_daily.json"},
    "dividend": {"name": "中证红利", "tri": "csindex_h00922_daily.json"},
    "consumer": {"name": "中证主要消费", "tri": "csindex_h00932_daily.json"},
    "healthcare": {"name": "中证全指医药", "tri": "csindex_h00991_daily.json"},
}


def derive(val: pd.DataFrame, px: pd.DataFrame) -> pd.DataFrame:
    val = val.copy().sort_values("date").reset_index(drop=True)
    val["eps_ttm"] = val.close / val.pe; val["bps"] = val.close / val.pb
    val["graham_number"] = np.sqrt(22.5 * val.eps_ttm * val.bps); val["price_to_graham"] = val.close / val.graham_number
    val["graham_multiple"] = np.sqrt(val.pe * val.pb / 22.5); val["earnings_yield_pct"] = 100.0 / val.pe
    val["graham_index"] = val.earnings_yield_pct / val.cn_10y; val["implied_roe_pct"] = val.pb / val.pe * 100.0
    for col in ["pe", "pb", "graham_multiple", "graham_index"]:
        vals = val[col].to_numpy(float); val[col + "_pct"] = [100.0 * np.count_nonzero(vals[: i + 1] <= x) / (i + 1) for i, x in enumerate(vals)]
    val["history_count"] = np.arange(1, len(val) + 1); td = px.index.to_numpy(); idx = np.searchsorted(td, val.date.to_numpy(), side="right")
    val["exec_idx"] = idx; val["exec_date"] = pd.NaT; ok = idx < len(px); val.loc[ok, "exec_date"] = td[idx[ok]]
    val["exec_close"] = np.nan; val.loc[ok, "exec_close"] = px.close.to_numpy()[idx[ok]]
    return val


def load_legu(key: str) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    pe = pd.DataFrame(json.loads((RAW / f"legulegu_{key}_index-basic-pe.json").read_text(encoding="utf-8"))["data"])
    pb = pd.DataFrame(json.loads((RAW / f"legulegu_{key}_index-basic-pb.json").read_text(encoding="utf-8"))["data"])
    for f in [pe, pb]: f["date"] = pd.to_datetime(f["date"]).astype("datetime64[ns]")
    val = pe[["date", "close", "addTtmPe"]].rename(columns={"addTtmPe": "pe"}).merge(pb[["date", "addPb"]].rename(columns={"addPb": "pb"}), on="date", validate="one_to_one")
    for c in ["close", "pe", "pb"]: val[c] = pd.to_numeric(val[c], errors="coerce")
    tri = pd.DataFrame(json.loads((RAW / LEGU[key]["tri"]).read_text(encoding="utf-8"))["data"])
    tri["date"] = pd.to_datetime(tri.tradeDate, format="%Y%m%d").astype("datetime64[ns]").dt.normalize(); tri["close"] = pd.to_numeric(tri.close, errors="coerce")
    # Vendor includes start-date boundary row (2005-01-01, a market holiday).
    tri = tri[tri.date > pd.Timestamp("2005-01-01")].drop_duplicates("date").sort_values("date").set_index("date")
    px = pd.DataFrame({"close": tri.close.astype(float)}); px["open"] = px.close; px["high"] = px.close; px["low"] = px.close; px["volume"] = 0.0
    bonds = pd.DataFrame(json.loads((RAW / "eastmoney_cn_bond_yield.json").read_text(encoding="utf-8"))["rows"]); bonds["date"] = pd.to_datetime(bonds.date).astype("datetime64[ns]"); bonds["cn_10y"] = pd.to_numeric(bonds.cn_10y, errors="coerce")
    bonds = bonds.set_index("date").sort_index()[["cn_10y"]]
    val = pd.merge_asof(val, bonds, left_on="date", right_index=True, direction="backward", allow_exact_matches=True)
    val = derive(val, px)
    meta = {"source": "Legulegu monthly overall addTtmPe/addPb", "raw_pe_rows": len(pe), "raw_pb_rows": len(pb), "tri_rows": len(px)}
    return px, val, meta


def load_monthly_from_existing(key: str) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    if key == "star50": _, px, weekly = mg.load_index("star50"); src = "Danjuan weekly PE/PB aggregated to month-end"
    else: _, px, weekly = ex.load_hktech(); src = "xushilu daily PE/PB aggregated to month-end"
    weekly = weekly.copy(); weekly["month"] = weekly.date.dt.to_period("M"); val = weekly.sort_values("date").groupby("month", as_index=False).tail(1).drop(columns="month").sort_values("date").reset_index(drop=True)
    val = derive(val[["date", "pe", "pb", "close", "cn_10y", "exec_close"]].copy(), px)
    return px, val, {"source": src, "weekly_input_rows": len(weekly), "tri_rows": len(px)}


def load(key: str): return load_legu(key) if key in LEGU else load_monthly_from_existing(key)


def run(key: str) -> dict:
    name = LEGU[key]["name"] if key in LEGU else ("科创50" if key == "star50" else "中证港股通科技"); out = OUT_BASE / key; out.mkdir(parents=True, exist_ok=True); px, val, meta = load(key)
    # Loss-making periods invalidate PE/R/GI; PB remains positive. Preserve a
    # consistent finite sample across indicators for comparable candidate grids.
    invalid = (~np.isfinite(val[["pe", "pb", "graham_multiple", "graham_index"]])).any(axis=1) | (val[['pe','pb']] <= 0).any(axis=1); dropped = int(invalid.sum()); val = val.loc[~invalid].reset_index(drop=True)
    # Recompute expanding ranks after cleaning.
    for col in ["pe", "pb", "graham_multiple", "graham_index"]:
        vals = val[col].to_numpy(float); val[col + "_pct"] = [100.0 * np.count_nonzero(vals[: i + 1] <= x) / (i + 1) for i, x in enumerate(vals)]
    val.to_csv(out / "monthly_valuation_features.csv", index=False, encoding="utf-8-sig")
    final_price = float(px.close.iloc[-1]); bench_curve, bench_blot = gb.daily_curve(px, val, np.ones(len(val), dtype=np.int8)); bench = gb.metrics(bench_curve, bench_blot); bench["calendar_exposure"] = 1.0
    rules = mg.candidate_rules(val); rows = []
    for i, r in enumerate(rules):
        q = fast_trade_stats(val, gb.targets_for(val, r), final_price); rows.append(asdict(r) | q | {"rule_idx": i, "indicator": {"pe": "PE-TTM", "pb": "PB", "graham_multiple": "R", "graham_index": "GI"}[r.metric]})
    grid = pd.DataFrame(rows); grid.to_csv(out / "all_rules.csv", index=False, encoding="utf-8-sig")
    profit, counts = [], []
    for ind in ["PE-TTM", "PB", "R", "GI"]:
        g = grid[grid.indicator == ind].sort_values(["terminal_multiple", "wins", "rule_idx"], ascending=[False, False, True]); profit.append(g.iloc[0].to_dict())
        h = grid[(grid.indicator == ind) & (grid.terminal_multiple > 1.0)].sort_values(["wins", "terminal_multiple", "win_rate", "rule_idx"], ascending=[False, False, False, True]); counts.append(h.iloc[0].to_dict())
    def details(items):
        result = []
        for row in items:
            rule = gb.Rule(row["family"], row["metric"], row["direction"], row["buy"], row["sell"], row["mode"], int(row["min_obs"])); curve, blot = gb.daily_curve(px, val, gb.targets_for(val, rule)); m = gb.metrics(curve, blot)
            if not np.isclose(float(curve.iloc[-1]) / 100000.0, row["terminal_multiple"], rtol=1e-9): raise AssertionError((key, row["indicator"], curve.iloc[-1], row["terminal_multiple"]))
            result.append(m | {k: row[k] for k in ["indicator", "family", "mode", "buy", "sell", "terminal_multiple", "wins", "losses", "round_trips", "signal_wins", "signal_losses", "win_rate", "forced_close"]})
            slug = row["indicator"].replace("-TTM", "").lower(); blot.to_csv(out / f"trades_{'profit' if items is profit else 'count'}_{slug}.csv", index=False, encoding="utf-8-sig")
        return result
    pdet, cdet = details(profit), details(counts); pd.DataFrame(pdet).to_csv(out / "best_profit_by_indicator.csv", index=False, encoding="utf-8-sig"); pd.DataFrame(cdet).to_csv(out / "most_wins_by_indicator.csv", index=False, encoding="utf-8-sig")
    summary = {"key": key, "name": name, "meta": meta | {"invalid_rows_dropped": dropped}, "observations": len(val), "start": str(val.date.iloc[0].date()), "end": str(val.date.iloc[-1].date()), "years": (val.date.iloc[-1] - val.date.iloc[0]).days / 365.25, "candidate_count": len(rules), "benchmark": bench, "latest": {c: float(val[c].iloc[-1]) for c in ["close", "pe", "pb", "graham_multiple", "graham_index", "implied_roe_pct"]}, "best_profit": pdet, "most_wins": cdet}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=lambda z: None), encoding="utf-8")
    print(f"\n== {name} == {len(val)} months {val.date.iloc[0].date()}..{val.date.iloc[-1].date()} dropped={dropped} rules={len(rules)} source={meta['source']}")
    print(f"Benchmark ending={bench['ending_value']:,.0f} CAGR={bench['cagr']:.2%} MDD={bench['max_drawdown']:.2%}")
    cols = ["indicator", "mode", "buy", "sell", "ending_value", "cagr", "max_drawdown", "wins", "losses", "win_rate", "signal_wins", "signal_losses"]
    print("MAX PROFIT\n" + pd.DataFrame(pdet)[cols].round(4).to_string(index=False)); print("MOST WINS\n" + pd.DataFrame(cdet)[cols].round(4).to_string(index=False))
    return summary


def main():
    all_summaries = [run(k) for k in ["csi300", "dividend", "consumer", "healthcare", "star50", "hktech"]]
    (OUT_BASE / "all_summaries.json").write_text(json.dumps(all_summaries, ensure_ascii=False, indent=2, default=lambda z: None), encoding="utf-8")


if __name__ == "__main__": main()
