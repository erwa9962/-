"""Refresh public valuation snapshots. Failures keep the previous cache intact."""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .settings import ROOT, load_config


RAW = ROOT / "data" / "raw"
CACHE = ROOT / "data" / "monitor" / "cache"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def http_bytes(url: str, referer: str, timeout: int = 25, retries: int = 3) -> bytes:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = Request(url, headers={"User-Agent": UA, "Referer": referer, "Accept": "*/*"})
            with urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            last = exc
            if attempt + 1 < retries:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"request failed after {retries} attempts: {url}: {last}")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def refresh_danjuan(index: dict) -> dict:
    code = index["dj_code"]
    referer = "https://danjuanfunds.com/dj-valuation-table-detail/" + code
    metrics = ["pe", "pb", "roe"]
    for metric in metrics:
        # US index history endpoints require a non-empty extra query parameter.
        url = f"https://danjuanfunds.com/djapi/index_eva/{metric}_history/{code}?day=all&type={metric}"
        payload = json.loads(http_bytes(url, referer).decode("utf-8"))
        prop = f"index_eva_{metric}_growths"
        rows = (payload.get("data") or {}).get(prop)
        if payload.get("result_code") != 0 or not isinstance(rows, list) or not rows:
            raise RuntimeError(f"Danjuan {code} {metric}: invalid response {payload.get('result_code')} {payload.get('message')}")
        # Keep the exact shape consumed by the research loaders.
        atomic_write(RAW / f"danjuan_{code.lower()}_{metric}.json", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    detail_url = f"https://danjuanfunds.com/djapi/index_eva/detail/{code}"
    detail = json.loads(http_bytes(detail_url, referer).decode("utf-8"))
    if detail.get("result_code") != 0 or not isinstance(detail.get("data"), dict):
        raise RuntimeError(f"Danjuan {code} detail invalid")
    atomic_write(CACHE / f"{index['id']}_current.json", json.dumps({"retrieved_at": datetime.now(timezone.utc).isoformat(), "detail": detail["data"]}, ensure_ascii=False, separators=(",", ":")))
    return {"ok": True, "pe": detail["data"].get("pe"), "pb": detail["data"].get("pb"), "date": detail["data"].get("date")}


def refresh_xushilu(index: dict) -> dict:
    code = index["dj_code"]
    referer = f"https://xushilu.com/valuation/{code}"
    last = {}
    for metric in ["pe_ttm", "pb"]:
        url = f"https://xushilu.com/api/valuation/{code}/history?metric={metric}&window=10y"
        payload = json.loads(http_bytes(url, referer).decode("utf-8"))
        rows = (payload.get("data") or {}).get("series")
        if not isinstance(rows, list) or len(rows) < 50:
            raise RuntimeError(f"xushilu {code} {metric}: invalid history")
        atomic_write(RAW / f"xushilu_{code}_{metric}_10y.json", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        last[metric] = rows[-1]
    return {"ok": True, "pe": last["pe_ttm"].get("value"), "pb": last["pb"].get("value"), "date": last["pb"].get("trade_date")}


def refresh_bond() -> dict:
    params = {"type": "RPTA_WEB_TREASURYYIELD", "sty": "ALL", "st": "SOLAR_DATE", "sr": "-1",
              "token": "894050c76af8597a853f5b408b759f5d", "p": "1", "ps": "60", "pageNo": "1", "pageNum": "1"}
    url = "https://datacenter.eastmoney.com/api/data/get?" + urlencode(params)
    payload = json.loads(http_bytes(url, "https://data.eastmoney.com/cjsj/zmgzsyl.html").decode("utf-8"))
    rows = ((payload.get("result") or {}).get("data") or [])
    if not rows or not any(r.get("EMM00166466") is not None for r in rows):
        raise RuntimeError("Eastmoney bond-yield payload invalid")
    atomic_write(CACHE / "cn_bond_recent.json", json.dumps({"retrieved_at": datetime.now(timezone.utc).isoformat(), "rows": rows}, ensure_ascii=False, separators=(",", ":")))
    # Merge recent observations into the normalized full-history file consumed
    # by the research loaders. This keeps scheduled future weeks extensible.
    raw_path = RAW / "eastmoney_cn_bond_yield.json"
    try:
        old = json.loads(raw_path.read_text(encoding="utf-8")) if raw_path.exists() else {"rows": []}
        merged = {str(r.get("date"))[:10]: r for r in old.get("rows", [])}
        for r in rows:
            d = str(r.get("SOLAR_DATE", ""))[:10]
            merged[d] = {"date": d, "cn_10y": r.get("EMM00166466"), "us_10y": r.get("EMG00001310")}
        old["rows"] = [merged[d] for d in sorted(merged)]
        old["source"] = "Eastmoney RPTA_WEB_TREASURYYIELD (China and US 10Y)"
        atomic_write(raw_path, json.dumps(old, ensure_ascii=False, separators=(",", ":")))
    except Exception:
        pass
    return {"ok": True, "rows": len(rows), "latest_date": str(rows[0].get("SOLAR_DATE", ""))[:10]}


def refresh_csi_returns(cache_only: bool = True) -> list[dict]:
    jobs = [
        ("H00300", "csindex_h00300_daily.json"), ("000688CNY01", "csindex_000688cny01_daily.json"),
        ("931573HKD01", "csindex_931573hkd01_daily.json"), ("H20269", "csindex_h20269_daily.json"),
        ("H21068", "csindex_h21068_daily.json"), ("H00991", "csindex_h00991_daily.json"),
        ("H20596", "csindex_h20596_daily.json"),
    ]
    status = []
    now_local = datetime.now(); today = now_local.strftime("%Y%m%d"); today_iso = now_local.strftime("%Y-%m-%d")
    for code, filename in jobs:
        try:
            cache_file = RAW / filename
            old_rows = {}
            if cache_file.exists():
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                old_rows = {str(r.get("tradeDate")): r for r in (cached.get("data") or [])}
            # Incremental window: re-fetch recent sessions and merge by date.
            # Full ten-year downloads are slow through urllib and can time out.
            from datetime import timedelta
            start = (now_local - timedelta(days=90)).strftime("%Y%m%d") if old_rows else "20160101"
            url = "https://www.csindex.com.cn/csindex-home/perf/index-perf?" + urlencode({"indexCode": code, "startDate": start, "endDate": today})
            payload = json.loads(http_bytes(url, "https://www.csindex.com.cn/", timeout=20, retries=2).decode("utf-8"))
            fresh = payload.get("data") or []
            if str(payload.get("code")) != "200" or not fresh:
                raise RuntimeError(f"invalid CSI payload rows={len(fresh)}")
            merged = dict(old_rows); merged.update({str(r.get("tradeDate")): r for r in fresh})
            rows = [merged[d] for d in sorted(merged)]
            saved = {"code": payload.get("code"), "msg": payload.get("msg"), "data": rows}
            atomic_write(cache_file, json.dumps(saved, ensure_ascii=False, separators=(",", ":")))
            status.append({"code": code, "ok": True, "rows": len(rows), "fresh": len(fresh), "last": rows[-1].get("tradeDate")})
        except Exception as exc:
            status.append({"code": code, "ok": False, "error": str(exc)[:180]})
    # Tencent total-return series for ChiNext. Keep full cached history and merge
    # a fresh tail rather than requiring the endpoint to return ten years at once.
    try:
        cache_file = RAW / "tencent_sz399606_daily.json"
        old = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {"rows": [], "fields": ["date", "open", "close", "high", "low", "volume"]}
        url = "https://web.ifzq.gtimg.cn/appstock/app/kline/kline?" + urlencode({"param": f"sz399606,day,2022-01-01,{today_iso},1200"})
        payload = json.loads(http_bytes(url, "https://gu.qq.com/").decode("utf-8").strip())
        tail = payload["data"]["sz399606"]["day"]
        if not tail:
            raise RuntimeError("empty Tencent tail")
        merged = {r[0]: r for r in old.get("rows", [])}
        merged.update({r[0]: r for r in tail})
        out = {"source": "Tencent Finance public K-line endpoint", "retrieved_at": datetime.now(timezone.utc).isoformat(), "code": "sz399606", "fields": ["date", "open", "close", "high", "low", "volume"], "rows": [merged[d] for d in sorted(merged)]}
        atomic_write(cache_file, json.dumps(out, ensure_ascii=False, separators=(",", ":")))
        status.append({"code": "399606", "ok": True, "last": tail[-1][0]})
    except Exception as exc:
        status.append({"code": "399606", "ok": False, "error": str(exc)[:180]})
    for code in ["us.INX", "us.NDX"]:
        try:
            cache_file = RAW / f"tencent_{code}_daily.json"
            old = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {"rows": [], "fields": ["date", "open", "close", "high", "low", "volume"]}
            url = "https://web.ifzq.gtimg.cn/appstock/app/kline/kline?" + urlencode({"param": f"{code},day,2016-01-01,{today_iso},1200"})
            payload = json.loads(http_bytes(url, "https://gu.qq.com/").decode("utf-8").strip())
            tail = payload["data"][code]["day"]
            if not tail: raise RuntimeError("empty Tencent tail")
            merged = {r[0]: r for r in old.get("rows", [])}; merged.update({r[0]: r for r in tail})
            out = {"source": "Tencent Finance public K-line endpoint", "retrieved_at": datetime.now(timezone.utc).isoformat(), "code": code, "fields": ["date", "open", "close", "high", "low", "volume"], "rows": [merged[d] for d in sorted(merged)]}
            atomic_write(cache_file, json.dumps(out, ensure_ascii=False, separators=(",", ":")))
            status.append({"code": code, "ok": True, "last": tail[-1][0]})
        except Exception as exc:
            status.append({"code": code, "ok": False, "error": str(exc)[:180]})
    return status


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--skip-returns", action="store_true"); ap.add_argument("--only", choices=["values", "returns"], default="values")
    args = ap.parse_args(argv); cfg = load_config(); CACHE.mkdir(parents=True, exist_ok=True)
    status: dict = {"time": datetime.now(timezone.utc).isoformat(), "values": {}, "returns": []}
    if args.only == "values":
        try: status["bond"] = refresh_bond()
        except Exception as exc: status["bond"] = {"ok": False, "error": str(exc)[:180]}
        for index in cfg["indices"]:
            try:
                status["values"][index["id"]] = refresh_xushilu(index) if index["source"] == "xushilu" else refresh_danjuan(index)
            except Exception as exc:
                status["values"][index["id"]] = {"ok": False, "error": str(exc)[:180]}
        if not args.skip_returns: status["returns"] = refresh_csi_returns()
    else:
        status["returns"] = refresh_csi_returns()
    atomic_write(CACHE / "last_refresh.json", json.dumps(status, ensure_ascii=False, indent=2))
    for k, v in status["values"].items(): print(k, v)
    if "bond" in status: print("bond", status["bond"])
    for r in status["returns"]: print("return", r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
