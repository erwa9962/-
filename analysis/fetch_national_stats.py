"""Download the public holder-statistics tables used by the national-team research.

Eastmoney is a disclosure aggregator, not the original reporting institution.
Raw responses are kept byte-for-byte so every derived number can be audited.
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "authoritative"
OUT = RAW / "stats_history"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"
API = "https://datacenter.eastmoney.com/api/data/v1/get"


def fetch_json(url: str, headers: dict[str, str], attempts: int = 4):
    for n in range(attempts):
        try:
            req = Request(url, headers={"User-Agent": UA, **headers})
            with urlopen(req, timeout=40) as r:
                raw = r.read()
            return raw, json.loads(raw)
        except Exception:
            if n + 1 == attempts:
                raise
            time.sleep(1.5 * (n + 1))


def fetch_quarter(date: str):
    target = OUT / f"stats_{date}.json"
    if target.exists():
        rows = json.loads(target.read_bytes())
        if rows and all(str(r.get("REPORT_DATE", ""))[:10] == date for r in rows):
            return date, len(rows), hashlib.sha256(target.read_bytes()).hexdigest(), "cached"
    rows, page, pages = [], 1, 1
    while page <= pages:
        params = {"columns": "ALL", "source": "WEB", "client": "WEB", "pageNumber": str(page), "pageSize": "500", "reportName": "RPT_NATIONAL_STATISTICS", "filter": f"(REPORT_DATE='{date}')"}
        url = API + "?" + urlencode(params)
        _, d = fetch_json(url, {"Referer": "https://data.eastmoney.com/gjdcg/"})
        if not d.get("success") or not isinstance(d.get("result"), dict):
            raise RuntimeError(f"{date} page {page}: {d.get('message') or d}")
        rows.extend(d["result"]["data"])
        pages = int(d["result"].get("pages") or 1)
        page += 1
        time.sleep(0.12)
    if not rows or any(str(r.get("REPORT_DATE", ""))[:10] != date for r in rows):
        raise RuntimeError(f"invalid response for {date}")
    codes = [str(r.get("SECURITY_CODE", "")).zfill(6) for r in rows]
    if len(codes) != len(set(codes)):
        raise RuntimeError(f"duplicate security rows for {date}")
    raw = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    target.write_bytes(raw)
    return date, len(rows), hashlib.sha256(raw).hexdigest(), "downloaded"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    dates = [d.strftime("%Y-%m-%d") for d in __import__("pandas").date_range("2015-03-31", "2026-09-30", freq="QE")]
    manifest = []
    # Politeness: a few concurrent connections, each source request is throttled.
    with cf.ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(fetch_quarter, date): date for date in dates}
        for f in cf.as_completed(futures):
            date = futures[f]
            try:
                d, n, sha, status = f.result()
                manifest.append({"report_date": d, "rows": n, "sha256": sha})
                print(d, n, status, flush=True)
            except Exception as e:
                print("ERROR", date, type(e).__name__, str(e)[:240], flush=True)
    if len(manifest) != len(dates):
        print(f"incomplete: {len(manifest)}/{len(dates)}")
        return 1
    manifest.sort(key=lambda x: x["report_date"])
    target = OUT / "manifest.json"
    if not target.exists():
        target.write_text(json.dumps({"source": API, "table": "RPT_NATIONAL_STATISTICS", "note": "Eastmoney aggregation of public periodic reports; not an official national-team ledger", "responses": manifest}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
