"""Build stock-level disclosed-share positions for daily mark-to-market estimation."""
from __future__ import annotations
import csv, json
from pathlib import Path

from national_team_direct import RAW, OUT, INDICES, CORE, BROAD_ADD, csi_constituents, cni_constituents

REPORT = "2026-09-30"

def main():
    stats = {str(r["SECURITY_CODE"]).zfill(6): r for r in json.loads((RAW / "stats_history" / f"stats_{REPORT}.json").read_text(encoding="utf-8"))}
    positions = []
    for iid, iname, icode, provider in INDICES:
        _, members = csi_constituents(icode) if provider == "CSI" else cni_constituents()
        for m in members:
            r = stats.get(m["code"])
            if not r: continue
            sh = [float(r.get(f"TOTALSHARES_SUM_{j}") or 0) for j in range(5)]
            mv = [float(r.get(f"MARKETCAP_SUM_{j}") or 0) for j in range(5)]
            core_sh, broad_sh = sum(sh[j] for j in CORE), sum(sh[j] for j in CORE + BROAD_ADD)
            if broad_sh <= 0: continue
            exchange = m["exchange"]
            market = 1 if "上海" in exchange else 0
            positions.append({"index_id": iid, "index_name": iname, "security_code": m["code"], "security_name": r.get("SECURITY_NAME_ABBR") or m["name"], "exchange": exchange, "quote_secid": f"{market}.{m['code']}", "report_date": REPORT, "core_shares": int(round(core_sh)), "broad_shares": int(round(broad_sh)), "core_report_mv": sum(mv[j] for j in CORE), "broad_report_mv": sum(mv[j] for j in CORE + BROAD_ADD)})
    order = {x[0]: i for i, x in enumerate(INDICES)}
    positions.sort(key=lambda x: (order[x["index_id"]], x["security_code"]))
    target = OUT / "direct_positions.csv"
    with target.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(positions[0])); w.writeheader(); w.writerows(positions)
    print("positions", len(positions), "unique stocks", len({p["security_code"] for p in positions}), "file", target)

if __name__ == "__main__": main()
