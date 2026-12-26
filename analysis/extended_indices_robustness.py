"""Chronological holdout checks for HK Connect Tech and three diversifying A-share indices."""
from __future__ import annotations

import json

import pandas as pd

import extended_indices_graham as ex
import graham_backtest as gb
import multi_index_graham as mg
from other_indices_robustness import window_result


SPLITS = {
    "dividend": ("2016-12-27", "2022-12-30", "2023-01-03", "2026-12-25"),
    "consumer": ("2016-12-27", "2022-12-30", "2023-01-03", "2026-12-25"),
    "healthcare": ("2016-12-27", "2022-12-30", "2023-01-03", "2026-12-25"),
    "hktech": ("2021-11-22", "2024-12-31", "2025-01-02", "2026-12-24"),
}


def main() -> None:
    for key, (train_start, train_end, test_start, test_end) in SPLITS.items():
        cfg = ex.HK_CFG if key == "hktech" else mg.CONFIG[key]
        out = ex.OUT_BASE / key
        _, px, val = ex.load(key)
        train_val = val.loc[val.date <= pd.Timestamp(train_end)].copy().reset_index(drop=True)
        rules = mg.candidate_rules(train_val)  # raw thresholds learned only from train
        ed = val.exec_date.reset_index(drop=True)
        ep = val.exec_close.to_numpy(float)
        rows = []
        for i, r in enumerate(rules):
            targets = gb.targets_for(val, r)
            tr, tro = window_result(ed, targets, ep, px, train_start, train_end)
            te, teo = window_result(ed, targets, ep, px, test_start, test_end)
            rows.append({"rule_idx": i, "family": r.family, "metric": r.metric, "direction": r.direction,
                         "mode": r.mode, "buy": r.buy, "sell": r.sell, "train_multiple": tr, "train_orders": tro,
                         "test_multiple": te, "test_orders": teo})
        split = pd.DataFrame(rows)
        split.to_csv(out / "train_test_results.csv", index=False, encoding="utf-8-sig")
        s_tr = px.loc[train_start:train_end, "close"]; s_te = px.loc[test_start:test_end, "close"]
        bench_tr = float(s_tr.iloc[-1] / s_tr.iloc[0]) * (1 - gb.COST_ONE_WAY) ** 2
        bench_te = float(s_te.iloc[-1] / s_te.iloc[0]) * (1 - gb.COST_ONE_WAY) ** 2
        ordered = split.sort_values(["train_multiple", "train_orders", "rule_idx"], ascending=[False, True, True])
        best_tr = ordered.iloc[0].to_dict(); fam_best = ordered.groupby("family", sort=False).head(1)
        summary = {"train": [train_start, train_end], "test": [test_start, test_end], "train_weeks": len(train_val),
                   "candidate_count": len(rules), "benchmark_train": bench_tr, "benchmark_test": bench_te,
                   "train_selected": best_tr, "family_best": fam_best.to_dict("records")}
        (out / "robustness_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=lambda x: None), encoding="utf-8")
        print(f"\n== {cfg['name']} == train weeks={len(train_val)}, candidates={len(rules)}")
        print(f"Benchmarks: train {bench_tr:.4f}x | test {bench_te:.4f}x")
        print("Train-selected overall:", {k: best_tr[k] for k in ["family", "mode", "buy", "sell", "train_multiple", "train_orders", "test_multiple", "test_orders"]})
        print(fam_best[["family", "mode", "buy", "sell", "train_multiple", "train_orders", "test_multiple", "test_orders"]].to_string(index=False))


if __name__ == "__main__":
    main()
