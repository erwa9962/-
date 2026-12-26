"""ChiNext Index (399006) ten-year Graham-style timing backtest.

Inputs are raw public snapshots saved by ``analysis/fetch_data.py``.  Signals
use weekly PE(TTM), PB and China 10Y government-bond yields; orders are filled
at the *next trading day's close*, never on the observation date.

This is a research backtest, not investment advice.  The grid search is
explicitly in-sample and is reported alongside buy-and-hold and diagnostics
that expose over-fitting risk.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "reports" / "graham_chinext"
TRADING_DAYS = 252
COST_ONE_WAY = 0.0005  # 0.05%; ETF commission + slippage proxy, no stamp duty
START_CASH = 100_000.0


def _datetime(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series).astype("datetime64[ns]")


def _load_tencent(code: str) -> pd.DataFrame:
    raw = json.loads((RAW / f"tencent_{code}_daily.json").read_text(encoding="utf-8"))
    frame = pd.DataFrame(raw["rows"], columns=raw["fields"])
    frame["date"] = _datetime(frame["date"])
    frame = frame.set_index("date").sort_index()
    for col in ["open", "close", "high", "low", "volume"]:
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    if frame.index.has_duplicates or frame[["open", "close"]].isna().any().any():
        raise ValueError(f"Invalid price data: {code}")
    return frame


def load_market_data(return_series: str = "total") -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return (price-index frame, return vehicle frame, weekly valuation features).

    Valuation/accounting uses price index 399006. Realised wealth uses either
    that price index or the official total-return index 399606.
    """
    price_px = _load_tencent("sz399006")
    px = _load_tencent("sz399606") if return_series == "total" else price_px

    def leg(col: str) -> pd.DataFrame:
        obj = json.loads((RAW / f"danjuan_sz399006_{col}_all.json").read_text(encoding="utf-8"))["data"]
        frame = pd.DataFrame(obj[f"index_eva_{col}_growths"])
        frame["date"] = (
            pd.to_datetime(frame["ts"], unit="ms", utc=True)
            .dt.tz_convert("Asia/Shanghai").dt.tz_localize(None).dt.normalize().astype("datetime64[ns]")
        )
        return frame[["date", col]]

    val = leg("pe").merge(leg("pb"), on="date", how="inner", validate="one_to_one")
    for col in ["pe", "pb"]:
        val[col] = pd.to_numeric(val[col], errors="coerce")

    bond_raw = json.loads((RAW / "eastmoney_cn_bond_yield.json").read_text(encoding="utf-8"))
    bonds = pd.DataFrame(bond_raw["rows"])
    bonds["date"] = _datetime(bonds["date"])
    bonds = bonds.set_index("date").sort_index()
    bonds["cn_10y"] = pd.to_numeric(bonds["cn_10y"], errors="coerce").where(lambda x: x > 0)

    # Valuation and yield are measured on the signal date.  Danjuan stamps a
    # handful of weekly observations on Saturdays; as-of-backward supplies the
    # latest known trading close / bond yield without using future information.
    val = pd.merge_asof(val.sort_values("date"), price_px[["close"]], left_on="date", right_index=True,
                        direction="backward", allow_exact_matches=True)
    val = pd.merge_asof(val.sort_values("date").reset_index(drop=True), bonds[["cn_10y"]],
                        left_on="date", right_index=True, direction="backward", allow_exact_matches=True)
    if val[["pe", "pb", "close", "cn_10y"]].isna().any().any():
        raise ValueError("Missing inputs after alignment")

    # Accounting identities at index-point level:
    # EPS_TTM = index / PE_TTM; BVPS = index / PB;
    # Graham Number = sqrt(22.5 * EPS_TTM * BVPS).
    val["eps_ttm"] = val["close"] / val["pe"]
    val["bps"] = val["close"] / val["pb"]
    val["graham_number"] = np.sqrt(22.5 * val["eps_ttm"] * val["bps"])
    val["price_to_graham"] = val["close"] / val["graham_number"]
    # Equivalent closed form: sqrt(PE*PB/22.5); at 1.0 price equals Graham Number.
    val["graham_multiple"] = np.sqrt(val["pe"] * val["pb"] / 22.5)
    val["earnings_yield_pct"] = 100.0 / val["pe"]
    # "Graham index" used in Chinese fund analyses: earnings yield / 10Y CGB yield.
    val["graham_index"] = val["earnings_yield_pct"] / val["cn_10y"]
    val["implied_roe_pct"] = val["pb"] / val["pe"] * 100.0

    # Strictly expanding ranks: at any date only observations available then.
    # Percentile = share of history at or below today's reading (0..100).
    for col in ["pe", "pb", "graham_multiple", "graham_index"]:
        vals = val[col].to_numpy(dtype=float)
        ranks = []
        for i, x in enumerate(vals):
            ranks.append(100.0 * np.count_nonzero(vals[: i + 1] <= x) / (i + 1))
        val[col + "_pct"] = ranks
    val["history_count"] = np.arange(1, len(val) + 1)

    # Signal date d -> first trading session strictly after d; fill at its close.
    trading_dates = px.index.to_numpy()
    exec_idx = np.searchsorted(trading_dates, val["date"].to_numpy(), side="right")
    val["exec_idx"] = exec_idx
    val["exec_date"] = pd.NaT
    ok = exec_idx < len(px)
    val.loc[ok, "exec_date"] = trading_dates[exec_idx[ok]]
    val["exec_close"] = np.nan
    val.loc[ok, "exec_close"] = px["close"].to_numpy()[exec_idx[ok]]
    return price_px, px, val


@dataclass(frozen=True)
class Rule:
    family: str
    metric: str
    direction: str       # low_cheap or high_cheap
    buy: float
    sell: float
    mode: str = "raw"    # raw or expanding percentile
    min_obs: int = 0

    @property
    def label(self) -> str:
        op_buy = "<=" if self.direction == "low_cheap" else ">="
        op_sell = ">=" if self.direction == "low_cheap" else "<="
        suffix = "%" if self.mode == "percentile" else ""
        return f"{self.metric}: buy {op_buy} {self.buy:g}{suffix}, sell {op_sell} {self.sell:g}{suffix}"


def targets_for(val: pd.DataFrame, rule: Rule) -> np.ndarray:
    col = rule.metric + ("_pct" if rule.mode == "percentile" else "")
    x = val[col].to_numpy(dtype=float)
    enough = val["history_count"].to_numpy() >= max(1, rule.min_obs)
    if rule.direction == "low_cheap":
        can_buy, should_sell = x <= rule.buy, x >= rule.sell
    else:
        can_buy, should_sell = x >= rule.buy, x <= rule.sell
    state = False
    targets = np.zeros(len(val), dtype=np.int8)
    for i in range(len(val)):
        if not enough[i]:
            targets[i] = int(state)
            continue
        if not state and can_buy[i]:
            state = True
        elif state and should_sell[i]:
            state = False
        targets[i] = int(state)
    return targets


def quick_stats(val: pd.DataFrame, targets: np.ndarray, final_price: float,
                cost: float = COST_ONE_WAY, liquidate: bool = True) -> dict:
    """Terminal wealth / turnover using executable signals only."""
    ok = val["exec_date"].notna().to_numpy()
    t = targets[ok]
    prices = val.loc[ok, "exec_close"].to_numpy(dtype=float)
    wealth, held, orders = 1.0, 0, 0
    for i in range(len(t)):
        if i > 0 and held:
            wealth *= prices[i] / prices[i - 1]
        new = int(t[i])
        if new != held:
            wealth *= (1.0 - cost)
            held, orders = new, orders + 1
    if held and len(prices):
        wealth *= final_price / prices[-1]
        if liquidate:
            wealth *= (1.0 - cost)
            orders += 1
            held = 0
    return {"terminal_multiple": wealth, "orders": orders, "open_at_end": held}


def daily_curve(px: pd.DataFrame, val: pd.DataFrame, targets: np.ndarray,
                cost: float = COST_ONE_WAY, liquidate: bool = True) -> tuple[pd.Series, pd.DataFrame]:
    """Full mark-to-market curve and trade blotter for one target path."""
    ok = val["exec_date"].notna().to_numpy()
    actions = dict(zip(val.loc[ok, "exec_date"], targets[ok].astype(int)))
    if not actions:
        raise ValueError("No executable signals")
    first, last = min(actions), px.index.max()
    dates = px.loc[first:last].index
    price = px.loc[dates, "close"].to_numpy(dtype=float)
    equity = np.empty(len(dates), dtype=float)
    cash = START_CASH
    units = 0.0
    held = 0
    entry_cost = 0.0
    trades: list[dict] = []
    prior_eq = START_CASH
    for i, (d, p) in enumerate(zip(dates, price)):
        equity_now = cash + units * p
        if d in actions:
            new = actions[d]
            if new != held:
                if new == 1:
                    entry_cost = equity_now
                    units = equity_now * (1.0 - cost) / p
                    cash = 0.0
                    held = 1
                    trades.append({"date": d, "side": "BUY", "price": p, "reason": "signal", "equity_after": units * p})
                else:
                    cash = equity_now * (1.0 - cost)
                    units = 0.0
                    held = 0
                    trades.append({"date": d, "side": "SELL", "price": p, "reason": "signal", "equity_after": cash,
                                   "trade_return": cash / entry_cost - 1.0})
                equity_now = cash + units * p
            elif new == 1 and i == 0:
                # Regime was already long before the first executable signal (not used normally).
                entry_cost = equity_now
                units = equity_now * (1.0 - cost) / p
                cash = 0.0
                held = 1
                trades.append({"date": d, "side": "BUY", "price": p, "reason": "initial", "equity_after": units * p})
                equity_now = units * p
        # Forced liquidation is for comparable realised terminal wealth.
        if i == len(dates) - 1 and liquidate and held:
            cash = units * p * (1.0 - cost)
            units = 0.0
            held = 0
            trades.append({"date": d, "side": "SELL", "price": p, "reason": "end_of_test", "equity_after": cash,
                           "trade_return": cash / entry_cost - 1.0})
            equity_now = cash
        equity[i] = equity_now if held or units == 0 else equity_now
        prior_eq = equity[i]
    curve = pd.Series(equity, index=dates, name="equity")
    blotter = pd.DataFrame(trades)
    if not blotter.empty:
        blotter["date"] = pd.to_datetime(blotter["date"])
    return curve, blotter


def metrics(curve: pd.Series, blotter: pd.DataFrame, start: float = START_CASH) -> dict:
    end_val = float(curve.iloc[-1])
    years = (curve.index[-1] - curve.index[0]).days / 365.25
    total = end_val / start - 1.0
    cagr = (end_val / start) ** (1.0 / years) - 1.0 if years > 0 else np.nan
    rets = curve.pct_change().dropna()
    vol = float(rets.std(ddof=1) * math.sqrt(TRADING_DAYS)) if len(rets) > 2 else 0.0
    sharpe = float(rets.mean() / rets.std(ddof=1) * math.sqrt(TRADING_DAYS)) if vol > 0 else np.nan
    running = curve.cummax()
    dd = curve / running - 1.0
    mdd = float(dd.min())
    sells = blotter[blotter["side"] == "SELL"] if not blotter.empty else blotter
    wins = int((sells.get("trade_return", pd.Series(dtype=float)) > 0).sum())
    return {
        "start": str(curve.index[0].date()), "end": str(curve.index[-1].date()), "years": round(years, 3),
        "initial_capital": start, "ending_value": round(end_val, 2), "net_profit": round(end_val - start, 2),
        "total_return": total, "cagr": cagr, "annual_vol": vol, "sharpe_rf0": sharpe,
        "max_drawdown": mdd, "calmar": cagr / abs(mdd) if mdd < 0 else np.nan,
        "orders": int(len(blotter)), "round_trips": int(len(sells)), "wins": wins,
        "win_rate": wins / len(sells) if len(sells) else np.nan,
        "calendar_exposure": float((curve.index.isin([])).mean()) if False else np.nan,
    }


def candidate_rules(val: pd.DataFrame) -> list[Rule]:
    rules: list[Rule] = []
    # Raw economic/valuation thresholds.  Grids are coarse enough to inspect
    # neighbouring plateaus rather than fit individual weekly observations.
    for b in np.round(np.arange(1.78, 3.101, 0.02), 2):
        for s in np.round(np.arange(2.25, 5.501, 0.05), 2):
            if s >= b + 0.25:
                rules.append(Rule("Graham Number multiple (raw)", "graham_multiple", "low_cheap", float(b), float(s)))
    for b in np.round(np.arange(0.75, 2.201, 0.025), 3):
        for s in np.round(np.arange(0.35, 1.501, 0.025), 3):
            if b >= s + 0.15:
                rules.append(Rule("Graham index (raw)", "graham_index", "high_cheap", float(b), float(s)))
    for b in np.arange(23.0, 42.01, 0.5):
        for s in np.arange(45.0, 76.01, 1.0):
            if s >= b + 8:
                rules.append(Rule("PE-TTM only (raw)", "pe", "low_cheap", float(b), float(s)))
    for b in np.round(np.arange(3.05, 5.101, 0.05), 2):
        for s in np.round(np.arange(4.50, 9.301, 0.1), 2):
            if s >= b + 0.8:
                rules.append(Rule("PB only (raw)", "pb", "low_cheap", float(b), float(s)))

    # Expanding-history percentile rules, using no future observations.
    qs = np.arange(5.0, 51.0, 2.5)
    highs = np.arange(55.0, 96.0, 2.5)
    for metric, fam, direction in [
        ("graham_multiple", "Graham Number percentile", "low_cheap"),
        ("pe", "PE percentile", "low_cheap"),
        ("pb", "PB percentile", "low_cheap"),
    ]:
        for b in qs:
            for s in highs:
                if s >= b + 15:
                    rules.append(Rule(fam, metric, direction, float(b), float(s), "percentile", 52))
    # For Graham index higher=cheaper, so buy percentile is high and sell is low.
    for b in highs:
        for s in qs:
            if b >= s + 15:
                rules.append(Rule("Graham index percentile", "graham_index", "high_cheap", float(b), float(s), "percentile", 52))
    return rules


def evaluate_rule(px: pd.DataFrame, val: pd.DataFrame, rule: Rule, detailed: bool = False) -> dict:
    targets = targets_for(val, rule)
    q = quick_stats(val, targets, float(px["close"].iloc[-1]))
    row = asdict(rule) | {"label": rule.label} | q
    if detailed:
        curve, blotter = daily_curve(px, val, targets)
        mm = metrics(curve, blotter)
        # Exposure: reproduce holdings from trades by marking trade dates.
        units_days = 0
        held = False
        trade_map = dict(zip(blotter["date"], blotter["side"])) if not blotter.empty else {}
        for d in curve.index:
            side = trade_map.get(d)
            if side == "BUY":
                held = True
            elif side == "SELL":
                held = False
            units_days += int(held)
        mm["calendar_exposure"] = units_days / len(curve)
        row |= mm
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--return-series", choices=["total", "price"], default="total")
    ap.add_argument("--out-dir", default="")
    args = ap.parse_args()
    global OUT
    if args.out_dir:
        OUT = Path(args.out_dir)
        if not OUT.is_absolute():
            OUT = ROOT / OUT
    OUT.mkdir(parents=True, exist_ok=True)
    price_px, px, val = load_market_data(args.return_series)
    val.to_csv(OUT / "weekly_valuation_features.csv", index=False, encoding="utf-8-sig")
    px[["open", "close", "high", "low", "volume"]].to_csv(OUT / "daily_returns_series.csv", encoding="utf-8-sig")

    # Benchmark: buy at first executable valuation close and hold.
    targets_bh = np.ones(len(val), dtype=np.int8)
    bh_curve, bh_blotter = daily_curve(px, val, targets_bh)
    bh = metrics(bh_curve, bh_blotter)
    bh["calendar_exposure"] = 1.0
    bh["label"] = "Buy and hold (total-return index 399606)" if args.return_series == "total" else "Buy and hold (price index 399006)"
    bh_curve.to_frame().to_csv(OUT / "equity_buy_hold.csv", encoding="utf-8-sig")

    rules = candidate_rules(val)
    rows = [evaluate_rule(px, val, r) | {"rule_idx": i} for i, r in enumerate(rules)]
    grid = pd.DataFrame(rows)
    grid = grid.sort_values(["terminal_multiple", "orders"], ascending=[False, True]).reset_index(drop=True)
    grid.to_csv(OUT / "grid_results.csv", index=False, encoding="utf-8-sig")

    # Re-run best and best per family with full daily metrics.
    top_rules = [rules[int(i)] for i in grid.head(args.top)["rule_idx"]]
    detailed_top = [evaluate_rule(px, val, r, detailed=True) for r in top_rules]
    pd.DataFrame(detailed_top).to_csv(OUT / "top_detailed.csv", index=False, encoding="utf-8-sig")
    best_by_family = []
    best_targets = None
    for fam, grp in grid.groupby("family", sort=False):
        row = grp.iloc[0].to_dict()
        # Match row back to a deterministic rule by its parameters.
        match = Rule(fam, row["metric"], row["direction"], row["buy"], row["sell"], row["mode"], row["min_obs"])
        full = evaluate_rule(px, val, match, detailed=True)
        best_by_family.append(full)
    pd.DataFrame(best_by_family).to_csv(OUT / "best_by_family.csv", index=False, encoding="utf-8-sig")

    summary = {"return_series": args.return_series, "cost_one_way": COST_ONE_WAY, "benchmark": bh,
               "candidate_count": len(rules), "best": detailed_top[0], "best_by_family": best_by_family}
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=lambda z: None), encoding="utf-8")
    best_targets = targets_for(val, top_rules[0])
    best_curve, best_blotter = daily_curve(px, val, best_targets)
    best_curve.to_frame().to_csv(OUT / "equity_best.csv", encoding="utf-8-sig")
    best_blotter.to_csv(OUT / "trades_best.csv", index=False, encoding="utf-8-sig")
    print(f"candidates={len(rules)}  benchmark multiple={bh['ending_value']/bh['initial_capital']:.4f} CAGR={bh['cagr']:.2%} MDD={bh['max_drawdown']:.2%}")
    show = ["family", "buy", "sell", "terminal_multiple", "orders", "cagr", "max_drawdown", "round_trips", "calendar_exposure"]
    print("\nBEST BY FAMILY (in-sample)")
    print(pd.DataFrame(best_by_family)[show].to_string(index=False))
    print("\nTOP 15 OVERALL")
    print(pd.DataFrame(detailed_top)[show].to_string(index=False))


if __name__ == "__main__":
    main()
