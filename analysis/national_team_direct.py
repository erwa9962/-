"""National-team direct A-share holdings: auditable research calculation.

Numerator: Eastmoney's compilation of public periodic reports (an aggregator,
not an official national-team account). Denominator: official CSI/CNI current
free-float market value, rescaled to each report date with official index
closes. Historical membership is proxied by the latest official constituents.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import openpyxl
import xlrd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "authoritative"
OUT = ROOT / "data" / "national_team"
REPORTS = ROOT / "reports" / "national_team"
INDICES = [
    ("csi300", "沪深300", "000300", "CSI"),
    ("chinext", "创业板指", "399006", "CNI"),
    ("star50", "科创50", "000688", "CSI"),
    ("dividend_lowvol", "中证红利低波动", "H30269", "CSI"),
    ("consumer_leaders", "中证消费龙头", "931068", "CSI"),
    ("healthcare", "中证全指医药", "000991", "CSI"),
    ("coal", "中证煤炭", "399998", "CSI"),
]
CORE = (0, 1, 2)
BROAD_ADD = (3, 4)


def csi_constituents(code: str) -> tuple[str, list[dict]]:
    sheet = xlrd.open_workbook(str(RAW / f"{code}cons.xls")).sheet_by_index(0)
    rows = []
    for i in range(1, sheet.nrows):
        v = sheet.row_values(i)
        rows.append({"code": str(v[4]).split(".")[0].zfill(6), "name": str(v[5]), "exchange": str(v[7])})
    return str(int(sheet.cell_value(1, 0))), rows


def cni_constituents() -> tuple[str, list[dict]]:
    # This vendor workbook has a misleading dimension tag; normal mode reads all rows.
    wb = openpyxl.load_workbook(RAW / "399006_cons_history.xlsx", read_only=False, data_only=True)
    ws = wb[wb.sheetnames[0]]
    vals = list(ws.values)
    rows = []
    for row in vals[1:]:
        rows.append({"code": str(row[1]).split(".")[0].zfill(6), "name": str(row[2]), "exchange": "深圳证券交易所"})
    date = str(vals[1][0])[:10].replace("-", "")
    return date, rows


def official_closes(code: str, provider: str) -> dict[str, float]:
    if provider == "CSI":
        obj = json.loads((RAW / f"perf_{code}.json").read_text(encoding="utf-8-sig"))
        return {str(x["tradeDate"]): float(x["close"]) for x in obj["data"] if x.get("close") is not None}
    obj = json.loads((RAW / "cni_perf_399006.json").read_text(encoding="utf-8-sig"))
    return {str(x[0]).replace("-", ""): float(x[5]) for x in obj["data"]["data"] if x[5] is not None}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    stats_files = sorted((RAW / "stats_history").glob("stats_*.json"))
    stats = {}
    for f in stats_files:
        rows = json.loads(f.read_text(encoding="utf-8"))
        date = str(rows[0]["REPORT_DATE"])[:10]
        stats[date] = {str(r["SECURITY_CODE"]).zfill(6): r for r in rows}
    assert len(stats) == 47 and min(stats) == "2015-03-31" and max(stats) == "2026-09-30"
    all_rows, latest, peaks = [], {}, {}
    provenance = {}
    for iid, name, code, provider in INDICES:
        if provider == "CSI":
            cons_date, members = csi_constituents(code)
            feat = json.loads((RAW / f"feature_{code}.json").read_bytes())["data"]
            anchor_date = str(feat["tradeDate"])
            assert int(feat["consNum"]) == len(members)
            denom_anchor = float(feat["calMkvSum"]) * 1e8
        else:
            cons_date, members = cni_constituents()
            all_cni = json.loads((RAW / "cni_all.json").read_text(encoding="utf-8"))["data"]["rows"]
            rec = next(x for x in all_cni if x["indexcode"] == code)
            denom_anchor = float(rec["freeMarketValue"])
            closes = official_closes(code, provider)
            anchor_date = max(closes)
            assert abs(closes[anchor_date] - float(rec["closeingPoint"])) < 1e-4
        closes = official_closes(code, provider)
        assert anchor_date in closes
        p_anchor = closes[anchor_date]
        member_codes = {x["code"] for x in members}
        provenance[iid] = {"provider": provider, "constituents_as_of": cons_date, "constituent_count": len(members), "denominator_anchor_date": anchor_date, "official_ffmc_anchor_yuan": denom_anchor}
        idx_rows = []
        for date in sorted(stats):
            key = date.replace("-", "")
            # A quarter-end can be a weekend/holiday; use the last official close on or before it.
            close_keys = [k for k in closes if k <= key]
            if not close_keys:
                raise ValueError(f"no official close for {code} {date}")
            key = max(close_keys)
            denom = denom_anchor * closes[key] / p_anchor
            s = stats[date]
            match = [s[c] for c in member_codes if c in s]
            parts = [sum(float(r.get(f"MARKETCAP_SUM_{j}") or 0) for r in match) for j in range(5)]
            core = sum(parts[j] for j in CORE)
            broad = core + sum(parts[j] for j in BROAD_ADD)
            rec = {
                "index_id": iid, "index_name": name, "index_code": code, "report_date": date,
                "constituents_as_of": cons_date, "denominator_anchor_date": anchor_date,
                "close_date_used": key,
                "index_close": closes[key], "denominator_est_yi": denom / 1e8,
                "core_direct_yi": core / 1e8, "broad_direct_yi": broad / 1e8,
                "core_ratio_pct": 100 * core / denom, "broad_ratio_pct": 100 * broad / denom,
                "core_matched_stocks": sum(1 for r in match if sum(float(r.get(f'MARKETCAP_SUM_{j}') or 0) for j in CORE) > 0),
                "broad_matched_stocks": sum(1 for r in match if sum(float(r.get(f'MARKETCAP_SUM_{j}') or 0) for j in range(5)) > 0),
            }
            for j, label in enumerate(["secfin", "huijin", "am_plans", "legacy_rescue_funds", "social_pension_other"]):
                rec[f"{label}_yi"] = parts[j] / 1e8
            idx_rows.append(rec)
            all_rows.append(rec)
        latest[iid] = idx_rows[-1]
        peaks[iid] = {
            "core": max(idx_rows, key=lambda r: r["core_ratio_pct"]),
            "broad": max(idx_rows, key=lambda r: r["broad_ratio_pct"]),
        }
    fields = list(all_rows[0])
    with (OUT / "direct_history.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(all_rows)
    (OUT / "direct_latest.json").write_text(json.dumps({"latest": latest, "peaks": peaks, "provenance": provenance}, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# 国家队公开披露持仓：A股六指数直接持股层", "", "完整口径、ETF具名披露及限制见同目录 report.md。", "", "## 最新报告期", "", "金额：亿元；占比分母为按中证/国证官方点位缩放的自由流通市值估算。", "", "| 指数 | 报告期 | 核心口径金额 | 核心占比 | 宽口径金额 | 宽口径占比 | 核心/宽口径命中股票数 |", "|---|---|---:|---:|---:|---:|---:|"]
    for iid, name, *_ in INDICES:
        r = latest[iid]
        lines.append(f"| {name} | {r['report_date']} | {r['core_direct_yi']:,.2f} | {r['core_ratio_pct']:.3f}% | {r['broad_direct_yi']:,.2f} | {r['broad_ratio_pct']:.3f}% | {r['core_matched_stocks']}/{r['broad_matched_stocks']} |")
    lines += ["", "## 2015年以来回看峰值（仅直接持股，当前成分代理）", "", "| 指数 | 口径 | 峰值报告期 | 占比 | 较最新高 | 金额 | 估算自由流通市值 |", "|---|---|---|---:|---:|---:|---:|"]
    for iid, name, *_ in INDICES:
        for cal, label in [("core", "核心"), ("broad", "宽")]:
            r = peaks[iid][cal]; cur = latest[iid]
            c = f"{cal}_ratio_pct"; a = f"{cal}_direct_yi"
            lines.append(f"| {name} | {label} | {r['report_date']} | {r[c]:.3f}% | {cur[c]-r[c]:+.3f}个百分点 | {r[a]:,.2f} | {r['denominator_est_yi']:,.2f} |")
    lines += ["", "## 方法、来源和限制", "", "- 分子来自东方财富‘重要机构持股’数据中心按报告期汇总的上市公司定期报告披露；该站是第三方汇总器，不是国家队官方账本，金额是公开可识别持仓下限。", "- 核心口径：中国证券金融股份有限公司、中央汇金投资及资管、证金定制基金资产管理计划（源分类0/1/2）。宽口径另含2015年救市设立的5只国家队基金（分类3，后续已退出）及社保、基本养老、诚通、国新等（分类4）。", "- 分母锚点来自中证官网指数特征calMkvSum或国证官网indexList.freeMarketValue；历史值用官方指数每日收盘点位比例估算，不是历史直接披露的自由流通股市值。", "- 分子按最新官方成分名单回看全部历史报告期；历史调样、股本变动、价格变化和披露覆盖变化会影响结果，因此是研究代理，不是可成交组合，也不能宣称是国家队真实全量。", "- 本文件仅为直接持股层；ETF具名历史余额、当前披露限制及最终日报口径见 report.md。", ""]
    (REPORTS / "direct_layer.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
