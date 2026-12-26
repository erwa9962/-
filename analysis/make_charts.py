"""Render compact PNG charts from the reproducible backtest outputs."""
from __future__ import annotations

import sys
from pathlib import Path

import graham_backtest as gb

# Matplotlib is installed locally under .deps; runtime numpy/pandas stay intact.
ROOT = gb.ROOT
sys.path.insert(0, str(ROOT / ".deps"))
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib import font_manager


OUT = ROOT / "reports" / "graham_chinext"


def setup_font() -> None:
    for candidate in [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\simsun.ttc"]:
        if Path(candidate).exists():
            font_manager.fontManager.addfont(candidate)
            plt.rcParams["font.family"] = font_manager.FontProperties(fname=candidate).get_name()
            break
    plt.rcParams.update({"axes.unicode_minus": False, "figure.dpi": 150, "savefig.dpi": 180,
                         "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                         "grid.alpha": 0.22, "grid.linestyle": "--", "font.size": 10})


def main() -> None:
    setup_font()
    price_px, px, val = gb.load_market_data("total")
    rules = {
        "pb": gb.Rule("PB", "pb", "low_cheap", 3.3, 7.0),
        "r": gb.Rule("R", "graham_multiple", "low_cheap", 2.0, 4.05),
        "gi": gb.Rule("GI", "graham_index", "high_cheap", 2.0, 1.05),
    }
    curves, blotters = {}, {}
    for key, rule in rules.items():
        curves[key], blotters[key] = gb.daily_curve(px, val, gb.targets_for(val, rule))
    curves["bh"], _ = gb.daily_curve(px, val, gb.np.ones(len(val), dtype=gb.np.int8))

    blue, orange, green, gray, red = "#2563eb", "#d97706", "#0f8a6c", "#6b7280", "#dc2626"
    fig, axes = plt.subplots(3, 1, figsize=(13.2, 12.2), gridspec_kw={"height_ratios": [1.35, 1, 1], "hspace": 0.32})

    ax = axes[0]
    styles = [
        ("bh", "创业板全收益指数：买入持有", gray, 1.8), 
        ("pb", "PB ≤ 3.3 买 / ≥ 7.0 卖（全样本最高）", blue, 2.4),
        ("r", "格雷厄姆倍数 ≤ 2.00 买 / ≥ 4.05 卖", orange, 2.25),
        ("gi", "格雷厄姆指数 ≥ 2.00 买 / ≤ 1.05 卖", green, 2.1),
    ]
    for key, label, color, lw in styles:
        s = curves[key]
        ax.plot(s.index, s / 1000.0, label=f"{label}  →  {s.iloc[-1]/10000:.2f} 万元", color=color, lw=lw)
    ax.set_yscale("log")
    ax.set_title("A  期初 10 万元：创业板全收益指数与格雷厄姆式择时（扣单边 0.05% 成本）", loc="left", fontsize=13, fontweight="bold", pad=10)
    ax.set_ylabel("账户权益（万元，对数轴）")
    ax.legend(loc="upper left", frameon=False, fontsize=9.5)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.set_xlim(curves["bh"].index.min(), curves["bh"].index.max())

    def valuation_panel(ax, col: str, title: str, buy_line: float, sell_line: float, color: str, blotter_key: str, direction: str) -> None:
        dates = val["date"]; y = val[col]
        ax.plot(dates, y, color=color, lw=1.75, label={"pb": "PB", "graham_multiple": "P ÷ 格雷厄姆数 ＝ √(PE×PB÷22.5)"}[col])
        ax.axhline(buy_line, color=green, ls="--", lw=1.1)
        ax.axhline(sell_line, color=red, ls="--", lw=1.1)
        lo, hi = float(y.min()), float(y.max())
        ax.text(dates.iloc[1], buy_line + (hi-lo)*.018, f"买入线 {buy_line:g}", color=green, fontsize=9)
        ax.text(dates.iloc[1], sell_line + (hi-lo)*.018, f"卖出线 {sell_line:g}", color=red, fontsize=9)
        if direction == "low_cheap":
            ax.axhspan(lo - .3, buy_line, color=green, alpha=.06)
            ax.axhspan(sell_line, hi + .3, color=red, alpha=.055)
        ax.set_ylim(lo - .15, hi + .25)
        ax.set_title(title, loc="left", fontsize=12, fontweight="bold", pad=8)
        ax.set_ylabel(col.replace("graham_multiple", "倍数"))
        ax.xaxis.set_major_locator(mdates.YearLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
        ax.set_xlim(dates.min(), dates.max())
        for _, trade in blotters[blotter_key].iterrows():
            sig = val.loc[val["exec_date"].eq(trade.date)].iloc[0]
            buy = trade.side == "BUY"
            ax.scatter(sig.date, sig[col], marker="^" if buy else "v", s=70, color=green if buy else red,
                       edgecolor="white", linewidth=.6, zorder=5)
            offset = -0.13 if buy else 0.10
            ax.annotate(f"{'买' if buy else '卖'} {sig.date:%Y-%m-%d}\n信号值 {sig[col]:.3f}",
                        xy=(sig.date, sig[col]), xytext=(0, -34 if buy else 20), textcoords="offset points",
                        ha="center", va="top" if buy else "bottom", fontsize=8.3, color=green if buy else red,
                        arrowprops={"arrowstyle": "-", "color": green if buy else red, "lw": .7, "alpha": .6})

    valuation_panel(axes[1], "pb", "B  市净率 PB：全样本收益最高的单一估值指标规则（仅 2 次完整交易）", 3.3, 7.0, blue, "pb", "low_cheap")
    valuation_panel(axes[2], "graham_multiple", "C  格雷厄姆数倍数：PE 与 PB 的几何合成，表现最好的完整格雷厄姆估值规则", 2.0, 4.05, orange, "r", "low_cheap")
    fig.text(0.085, 0.015, "数据：蛋卷公开历史 PE/PB（516 个周度观测，2016-12-26 至 2026-12-25）；腾讯行情；东方财富中国 10Y 国债收益率。信号日下一交易日收盘成交；现金收益按 0。", fontsize=8.7, color="#444")
    fig.subplots_adjust(left=.085, right=.985, top=.965, bottom=.065)
    fig.savefig(OUT / "graham_chinext_backtest.png", bbox_inches="tight")
    plt.close(fig)
    print(OUT / "graham_chinext_backtest.png")


if __name__ == "__main__":
    main()
