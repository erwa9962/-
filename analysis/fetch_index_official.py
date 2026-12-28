"""Save official CSI/CNI index inputs used by the national-team research."""
from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "authoritative"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"


def get(url: str, referer: str, attempts: int = 4):
    for n in range(attempts):
        try:
            with urlopen(Request(url, headers={"User-Agent": UA, "Referer": referer}), timeout=50) as r:
                return r.read()
        except Exception:
            if n + 1 == attempts:
                raise
            time.sleep(n + 1)


def save(name: str, raw: bytes) -> None:
    (OUT / name).write_bytes(raw)
    print(name, len(raw), flush=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for code in ["000300", "000688", "H30269", "931068", "000991", "399998"]:
        feature = get(f"https://www.csindex.com.cn/csindex-home/indexInfo/index-feature/{code}", "https://www.csindex.com.cn/")
        save(f"feature_{code}.json", feature)
        for kind in ("cons", "closeweight"):
            url = f"https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/{kind}/{code}{kind}.xls"
            save(f"{code}{kind}.xls", get(url, "https://www.csindex.com.cn/"))
        # Daily official closes are useful to rescale the official current free-float anchor.
        qs = urlencode({"indexCode": code, "startDate": "20150101", "endDate": "20261231"})
        try:
            save(f"perf_{code}.json", get("https://www.csindex.com.cn/csindex-home/perf/index-perf?" + qs, "https://www.csindex.com.cn/"))
        except Exception as e:
            print("perf failed", code, type(e).__name__, str(e)[:100], flush=True)
    # CNI: current list carries the official current free-float market value for ChiNext.
    qs = urlencode({"channelCode": "-1", "rows": "3000", "pageNum": "1"})
    save("cni_all.json", get("https://www.cnindex.com.cn/index/indexList?" + qs, "https://www.cnindex.com.cn/"))
    qs = urlencode({"indexcode": "399006"})
    save("399006_cons_history.xlsx", get("https://www.cnindex.com.cn/sample-detail/download-history?" + qs, "https://www.cnindex.com.cn/"))
    qs = urlencode({"indexCode": "399006", "startDate": "2015-01-01", "endDate": "2026-12-31", "frequency": "day"})
    save("cni_perf_399006.json", get("http://hq.cnindex.com.cn/market/market/getIndexDailyDataWithDataFormat?" + qs, "https://www.cnindex.com.cn/"))


if __name__ == "__main__":
    main()
