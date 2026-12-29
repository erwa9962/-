"""Daily mark-to-market estimate for already-disclosed national-team stakes.

Only public data are used: official CSI/CNI current free-float market value,
Eastmoney's aggregated disclosed component shares, and Eastmoney last prices.
No undisclosed holdings are inferred. A new quarter still requires disclosure.
"""
from __future__ import annotations

import copy
import csv
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .settings import ROOT

POSITIONS = ROOT / "data" / "national_team" / "direct_positions.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"
CN_TZ = ZoneInfo("Asia/Shanghai")
CSI_CODES = {"csi300": "000300", "star50": "000688", "dividend_lowvol": "H30269", "consumer_leaders": "931068", "healthcare": "000991", "coal": "399998"}


def _json(url: str, referer: str, attempts: int = 3) -> dict[str, Any]:
    error: Exception | None = None
    for n in range(attempts):
        try:
            with urlopen(Request(url, headers={"User-Agent": UA, "Referer": referer}), timeout=25) as resp:
                return json.load(resp)
        except Exception as exc:
            error = exc
            if n + 1 < attempts: time.sleep(n + 1)
    raise RuntimeError(f"request failed: {url.split('?')[0]}: {type(error).__name__}")


def _official_anchor(iid: str, today: str) -> dict[str, Any]:
    if iid in CSI_CODES:
        raw = _json(f"https://www.csindex.com.cn/csindex-home/indexInfo/index-feature/{CSI_CODES[iid]}", "https://www.csindex.com.cn/")
        d = raw["data"]
        return {"provider": "中证指数官网", "trade_date": datetime.strptime(str(d["tradeDate"]), "%Y%m%d").date().isoformat(), "free_float_yi": float(d["calMkvSum"]), "cons_num": int(d["consNum"])}
    raw = _json("https://www.cnindex.com.cn/index/indexList?" + urlencode({"channelCode": "-1", "rows": "3000", "pageNum": "1"}), "https://www.cnindex.com.cn/")
    row = next(x for x in raw["data"]["rows"] if str(x["indexcode"]) == "399006")
    # indexList has no trade date; pair it with the official daily quote.
    start = (datetime.strptime(today, "%Y-%m-%d").date() - timedelta(days=12)).isoformat()
    qs = urlencode({"indexCode": "399006", "startDate": start, "endDate": today, "frequency": "day"})
    perf = _json("http://hq.cnindex.com.cn/market/market/getIndexDailyDataWithDataFormat?" + qs, "https://www.cnindex.com.cn/")
    latest = max(perf["data"]["data"], key=lambda x: x[0])
    if abs(float(latest[5]) - float(row["closeingPoint"])) > 1e-4:
        raise ValueError("CNI indexList and official close are not from the same session")
    return {"provider": "国证指数官网", "trade_date": str(latest[0]), "free_float_yi": float(row["freeMarketValue"]) / 1e8, "cons_num": int(row["samplesize"])}


def _quotes(secids: list[str], chunk_size: int = 70) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    fields = "f2,f12,f13,f14,f124"
    for start in range(0, len(secids), chunk_size):
        qs = urlencode({"fltt": "2", "invt": "2", "fields": fields, "secids": ",".join(secids[start:start + chunk_size])})
        raw = _json("https://push2.eastmoney.com/api/qt/ulist.np/get?" + qs, "https://quote.eastmoney.com/")
        for x in (raw.get("data") or {}).get("diff") or []:
            try: price = float(x.get("f2"))
            except (TypeError, ValueError): continue
            if price <= 0: continue
            ts = int(x.get("f124") or 0)
            result[str(x["f12"])] = {"price": price, "timestamp": ts, "date": datetime.fromtimestamp(ts, CN_TZ).date().isoformat() if ts else None}
        if start + chunk_size < len(secids): time.sleep(0.15)
    return result


def live_daily(report: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(CN_TZ)
    today = now.date().isoformat()
    positions = list(csv.DictReader(POSITIONS.open(encoding="utf-8-sig")))
    for p in positions:
        p["core_shares"] = int(p["core_shares"]); p["broad_shares"] = int(p["broad_shares"])
        p["core_report_mv"] = float(p["core_report_mv"]); p["broad_report_mv"] = float(p["broad_report_mv"])
    secids = list(dict.fromkeys(p["quote_secid"] for p in positions))
    quotes = _quotes(secids)
    if len(quotes) < len(secids) * 0.8:
        raise RuntimeError(f"too few live quotes: {len(quotes)}/{len(secids)}")
    out: dict[str, Any] = {}
    for iid in report["indices"]:
        try:
            anchor = _official_anchor(iid, today)
        except Exception as exc:
            # One exchange endpoint timing out must not discard fresh estimates
            # for the other indices; attach_daily fills only this one from cache.
            print(f"National-team anchor unavailable for {iid}: {type(exc).__name__}: {str(exc)[:140]}")
            continue
        rows = [p for p in positions if p["index_id"] == iid]
        price_dates = [quotes[p["security_code"]]["date"] for p in rows if quotes.get(p["security_code"], {}).get("date") and (p["core_shares"] or p["broad_shares"])]
        quote_date = Counter(price_dates).most_common(1)[0][0] if price_dates else None
        core_yuan = broad_yuan = 0.0
        priced = fallback = 0
        for p in rows:
            q = quotes.get(p["security_code"])
            if q and q.get("price"):
                price = q["price"]; priced += 1
                core_yuan += p["core_shares"] * price
                broad_yuan += p["broad_shares"] * price
            else:
                fallback += 1
                core_yuan += p["core_report_mv"]; broad_yuan += p["broad_report_mv"]
        denom = float(anchor["free_float_yi"])
        core_yi, broad_yi = core_yuan / 1e8, broad_yuan / 1e8
        core_pct, broad_pct = 100 * core_yi / denom, 100 * broad_yi / denom
        peaks = report["indices"][iid]["direct_peak"]
        out[iid] = {
            "status": "live" if quote_date == anchor["trade_date"] else "date_mismatch",
            "as_of": anchor["trade_date"], "quote_date": quote_date, "disclosed_report_date": rows[0]["report_date"],
            "denominator_yi": denom, "denominator_source": anchor["provider"], "official_cons_num": anchor["cons_num"],
            "core_amount_yi": core_yi, "broad_amount_yi": broad_yi, "core_ratio_pct": core_pct, "broad_ratio_pct": broad_pct,
            "core_peak_gap_pp": core_pct - float(peaks["core"]["core_ratio_pct"]), "broad_peak_gap_pp": broad_pct - float(peaks["broad"]["broad_ratio_pct"]),
            "priced_stocks": priced, "fallback_stocks": fallback, "updated_at": now.isoformat(),
        }
    return out


def attach_daily(report: dict[str, Any], previous: dict[str, Any] | None = None, *, online: bool = True) -> dict[str, Any]:
    """Return a copy with a daily estimate; never let a quote failure stop the email."""
    result = copy.deepcopy(report); previous = previous or {}
    if online:
        try:
            fresh = live_daily(report)
            for iid, d in fresh.items(): result["indices"][iid]["daily"] = d
        except Exception as exc:
            print(f"National-team daily revaluation unavailable: {type(exc).__name__}: {str(exc)[:180]}")
    for iid, base in result["indices"].items():
        if base.get("daily"):
            continue
        old = previous.get(iid)
        if old:
            cached = dict(old); cached["status"] = "cached"; cached["cache_reason"] = "本次在线刷新未完成，沿用上次成功保存的日度重估。"
            base["daily"] = cached
    return result
