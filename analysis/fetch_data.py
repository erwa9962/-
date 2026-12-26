"""Fetch public inputs used by the ChiNext Graham backtest.

The script stores raw responses under data/raw so every calculation can be
re-run without network access.  It deliberately uses only the Python standard
library; pandas/numpy are used by the analysis script.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def get(url: str, referer: str, timeout: int = 30) -> bytes:
    req = Request(url, headers={"User-Agent": UA, "Referer": referer})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_tencent_daily(code: str = "sz399006", start: str = "2016-01-01", end: str = "2026-12-26") -> Path:
    """Page backwards through Tencent's public daily K-line endpoint."""
    rows: dict[str, list] = {}
    cursor = end
    for page in range(1, 8):
        url = (
            "https://web.ifzq.gtimg.cn/appstock/app/kline/kline?"
            + urlencode({"param": f"{code},day,{start},{cursor},1200"})
        )
        payload = json.loads(get(url, "https://gu.qq.com/").decode("utf-8"))
        if payload.get("code") != 0:
            raise RuntimeError(f"Tencent error: {payload}")
        node = payload["data"][code]["day"]
        if not node:
            if rows:
                break
            raise RuntimeError(f"No daily rows for {code}, cursor={cursor}")
        added = 0
        for row in node:
            if row[0] not in rows:
                rows[row[0]] = row
                added += 1
        oldest = min(rows)
        print(f"Tencent page {page}: {len(node)} rows, {node[0][0]}..{node[-1][0]}, total={len(rows)}")
        if oldest <= start or cursor <= start or added == 0:
            break
        cursor = (date.fromisoformat(oldest) - timedelta(days=1)).isoformat()
        time.sleep(0.4)
    out = RAW / f"tencent_{code}_daily.json"
    payload = {
        "source": "Tencent Finance public K-line endpoint",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "code": code,
        "fields": ["date", "open", "close", "high", "low", "volume"],
        "rows": [rows[d] for d in sorted(rows)],
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return out


def fetch_cn_bond_yield(start: str = "2015-01-01") -> Path:
    """Fetch Eastmoney's China-U.S. treasury yield table (China 10Y column)."""
    rows: list[dict] = []
    for page in range(1, 16):
        params = {
            "type": "RPTA_WEB_TREASURYYIELD", "sty": "ALL", "st": "SOLAR_DATE", "sr": "-1",
            "token": "894050c76af8597a853f5b408b759f5d", "p": str(page), "ps": "500",
            "pageNo": str(page), "pageNum": str(page),
        }
        url = "https://datacenter.eastmoney.com/api/data/get?" + urlencode(params)
        payload = json.loads(get(url, "https://data.eastmoney.com/cjsj/zmgzsyl.html").decode("utf-8"))
        data = ((payload.get("result") or {}).get("data") or [])
        if not data:
            break
        for r in data:
            rows.append({
                "date": str(r.get("SOLAR_DATE", ""))[:10],
                "cn_2y": r.get("EMM00588704"), "cn_5y": r.get("EMM00166462"),
                "cn_10y": r.get("EMM00166466"), "cn_30y": r.get("EMM00166469"),
                "us_10y": r.get("EMG00001310"), "us_2y": r.get("EMG00001306"),
            })
        oldest = min(str(r.get("SOLAR_DATE", ""))[:10] for r in data)
        print(f"Bond page {page}: {len(data)} rows, oldest={oldest}, total={len(rows)}")
        if oldest <= start:
            break
        time.sleep(0.3)
    rows.sort(key=lambda r: r["date"])
    out = RAW / "eastmoney_cn_bond_yield.json"
    payload = {
        "source": "Eastmoney datacenter RPTA_WEB_TREASURYYIELD",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "fields": {"cn_10y": "China 10-year government bond yield, percent"},
        "rows": rows,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prices", action="store_true")
    ap.add_argument("--total-return", action="store_true")
    ap.add_argument("--bonds", action="store_true")
    args = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    any_requested = args.prices or args.bonds or args.total_return
    if args.prices or not any_requested:
        print("saved", fetch_tencent_daily())
    if args.total_return:
        print("saved", fetch_tencent_daily(code="sz399606"))
    if args.bonds or not any_requested:
        print("saved", fetch_cn_bond_yield())


if __name__ == "__main__":
    main()
