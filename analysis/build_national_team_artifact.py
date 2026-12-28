"""Build the compact, auditable national-team artifact consumed by the daily monitor."""
from __future__ import annotations
import csv, json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "national_team"
AS_OF_VALUATION = "2026-12-25"

# Every row below was transcribed from section 9.2 '期末上市基金前十名持有人'
# in the fund's 2025 annual report. Amounts are manager-reported shares, not estimates.
# kind: core = HuiJin Investment / HuiJin Asset Management / a named HuiJin single plan;
#       broad_extra = a controlled China Chengtong platform expressly identified in its
#       2025-04-07 official announcement as having increased ETF holdings.
FUNDS = {
    "510300": {"name": "华泰柏瑞沪深300ETF", "index_id": "csi300", "manager": "华泰柏瑞基金", "total_shares": 88_829_587_690, "nav": 4.7536, "art_code": "AN202603301820868083", "q3_total_shares": 24_119_587_690},
    "510310": {"name": "易方达沪深300ETF", "index_id": "csi300", "manager": "易方达基金", "total_shares": 65_934_431_663, "nav": 4.5533, "art_code": "AN202603301820873936", "q3_total_shares": 12_031_903_922},
    "510330": {"name": "华夏沪深300ETF", "index_id": "csi300", "manager": "华夏基金", "total_shares": 47_424_849_828, "nav": 4.8214, "art_code": "AN202603301820866235", "q3_total_shares": 8_507_049_828},
    "159919": {"name": "嘉实沪深300ETF", "index_id": "csi300", "manager": "嘉实基金", "total_shares": 40_818_816_676, "nav": 4.8292, "art_code": "AN202603291820838477", "q3_total_shares": 6_866_316_676},
    "159915": {"name": "易方达创业板ETF", "index_id": "chinext", "manager": "易方达基金", "total_shares": 31_507_123_559, "nav": 3.1880, "art_code": "AN202603301820871603", "q3_total_shares": 20_615_471_290},
    "159977": {"name": "天弘创业板ETF", "index_id": "chinext", "manager": "天弘基金", "total_shares": 5_165_872_820, "nav": 1.6642, "art_code": "AN202603301820860392", "q3_total_shares": 4_077_872_820},
    "159952": {"name": "广发创业板ETF", "index_id": "chinext", "manager": "广发基金", "total_shares": 7_071_484_929, "nav": 1.9410, "art_code": "AN202603291820838636", "q3_total_shares": 6_058_284_929},
    "588080": {"name": "易方达科创50ETF", "index_id": "star50", "manager": "易方达基金", "total_shares": 51_511_628_122, "nav": 1.3705, "art_code": "AN202603301820873952", "q3_total_shares": 27_103_628_122},
    "588050": {"name": "工银瑞信科创50ETF", "index_id": "star50", "manager": "工银瑞信基金", "total_shares": 8_235_241_293, "nav": 1.3823, "art_code": "AN202603301820867383", "q3_total_shares": 6_845_241_293},
}
HOLDERS = [
    ("510300", "中央汇金资产管理有限责任公司", 37_858_474_974, "core", "汇金资管"),
    ("510300", "中央汇金投资有限责任公司", 35_654_598_859, "core", "汇金投资"),
    ("510300", "北京诚旸投资有限公司－诚旸灵活配置私募证券投资基金", 179_399_890, "broad_extra", "诚通系：诚旸投资"),
    ("510310", "中央汇金资产管理有限责任公司", 28_538_696_695, "core", "汇金资管"),
    ("510310", "中央汇金投资有限责任公司", 27_355_388_757, "core", "汇金投资"),
    ("510310", "易方达基金－中央汇金资产管理有限责任公司－易方达基金－汇金资管单一资产管理计划", 254_000_077, "core", "汇金资管单一计划"),
    ("510310", "北京诚旸投资有限公司－诚旸灵活配置私募证券投资基金", 146_903_433, "broad_extra", "诚通系：诚旸投资"),
    ("510330", "中央汇金资产管理有限责任公司", 21_090_791_723, "core", "汇金资管"),
    ("510330", "中央汇金投资有限责任公司", 20_937_230_572, "core", "汇金投资"),
    ("510330", "北京诚旸投资有限公司－诚旸灵活配置私募证券投资基金", 147_683_500, "broad_extra", "诚通系：诚旸投资"),
    ("510330", "北京诚旸投资有限公司－诚旸智能配置私募证券投资基金", 99_419_600, "broad_extra", "诚通系：诚旸投资"),
    ("159919", "中央汇金投资有限责任公司", 19_543_686_916, "core", "汇金投资"),
    ("159919", "中央汇金资产管理有限责任公司", 15_954_808_069, "core", "汇金资管"),
    ("159919", "北京诚旸投资有限公司－诚旸灵活配置私募证券投资基金", 157_519_700, "broad_extra", "诚通系：诚旸投资"),
    ("159919", "北京诚通金控投资有限公司", 124_001_926, "broad_extra", "诚通系：诚通金控"),
    ("159915", "中央汇金投资有限责任公司", 11_362_962_941, "core", "汇金投资"),
    ("159915", "中央汇金资产管理有限责任公司", 5_656_821_265, "core", "汇金资管"),
    ("159977", "中央汇金投资有限责任公司", 462_012_436, "core", "汇金投资"),
    ("159952", "中央汇金投资有限责任公司", 1_091_025_800, "core", "汇金投资"),
    ("159952", "北京诚通金控投资有限公司", 60_152_981, "broad_extra", "诚通系：诚通金控"),
    ("159952", "北京诚旸投资有限公司－诚旸灵活配置私募证券投资基金", 43_118_700, "broad_extra", "诚通系：诚旸投资"),
    ("588080", "中央汇金投资有限责任公司", 11_806_564_625, "core", "汇金投资"),
    ("588080", "中央汇金资产管理有限责任公司", 9_800_143_835, "core", "汇金资管"),
    ("588050", "中央汇金投资有限责任公司", 969_748_343, "core", "汇金投资"),
]

def main():
    direct = list(csv.DictReader((DATA / "direct_history.csv").open(encoding="utf-8-sig")))
    raw = json.loads((DATA / "direct_latest.json").read_text(encoding="utf-8"))
    holders = []
    for code, name, shares, kind, entity in HOLDERS:
        f = FUNDS[code]; assert shares <= f["total_shares"]
        holders.append({"fund_code": code, "fund_name": f["name"], "index_id": f["index_id"], "holder": name, "entity": entity, "kind": kind, "shares": shares, "ratio_of_fund_pct": 100 * shares / f["total_shares"], "nav": f["nav"], "amount_yi": shares * f["nav"] / 1e8})
    with (DATA / "etf_named_holdings.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(holders[0])); w.writeheader(); w.writerows(holders)
    by_idx = defaultdict(lambda: {"core": 0.0, "broad_extra": 0.0, "funds": []})
    for iid in ["csi300", "chinext", "star50", "dividend_lowvol", "consumer_leaders", "healthcare", "coal"]:
        by_idx[iid]  # Keep indices with no identified ETF holdings in the artifact.
    for code, f in FUNDS.items():
        hs = [h for h in holders if h["fund_code"] == code]
        if hs: by_idx[f["index_id"]]["funds"].append({"fund_code": code, "fund_name": f["name"], "art_code": f["art_code"], "total_shares": f["total_shares"], "q3_total_shares": f["q3_total_shares"], "q3_vs_annual_total_shares_pct": 100 * (f["q3_total_shares"] / f["total_shares"] - 1), "nav": f["nav"], "core_amount_yi": sum(h["amount_yi"] for h in hs if h["kind"] == "core"), "extra_amount_yi": sum(h["amount_yi"] for h in hs if h["kind"] == "broad_extra")})
        for h in hs: by_idx[f["index_id"]][h["kind"]] += h["amount_yi"]
    report = {"schema_version": 1, "valuation_anchor_date": AS_OF_VALUATION, "etf_named_disclosure_date": "2025-12-31", "definitions": {"core": "证金、汇金投资、汇金资管、证金定制资管计划及汇金资管具名单一计划", "broad": "核心+2015年五只历史救市基金+社保/基本养老/诚通/国新直接持股；ETF另含诚通旗下诚通金控、诚旸投资具名份额"}, "indices": {}}
    for iid, datum in by_idx.items():
        cur = raw["latest"][iid]; prov = raw["provenance"][iid]
        annual = next(r for r in direct if r["index_id"] == iid and r["report_date"] == "2025-12-31")
        den = float(annual["denominator_est_yi"])
        core_etf = datum["core"]; broad_etf = core_etf + datum["broad_extra"]
        dc = float(annual["core_direct_yi"]); db = float(annual["broad_direct_yi"])
        report["indices"][iid] = {
            "status": "available", "name": cur["index_name"], "code": cur["index_code"],
            "direct": {k: cur[k] for k in ["report_date", "core_direct_yi", "broad_direct_yi", "denominator_est_yi", "core_ratio_pct", "broad_ratio_pct", "core_matched_stocks", "broad_matched_stocks"]},
            "direct_peak": {cal: {k: raw["peaks"][iid][cal][k] for k in ["report_date", f"{cal}_direct_yi", f"{cal}_ratio_pct", "denominator_est_yi"]} for cal in ["core", "broad"]},
            "direct_peak_gap_pp": {cal: cur[f"{cal}_ratio_pct"] - raw["peaks"][iid][cal][f"{cal}_ratio_pct"] for cal in ["core", "broad"]},
            "official": prov,
            "etf": ({"status": "named_annual_only" if datum["funds"] else "not_detected_in_checked_reports", "as_of": "2025-12-31", "core_amount_yi": core_etf, "broad_amount_yi": broad_etf, "funds": datum["funds"]} | ({"checked_negative_funds": {"dividend_lowvol": "512890（华泰柏瑞红利低波ETF）", "consumer_leaders": "516130（华宝消费龙头ETF）、159520（工银瑞信消费龙头ETF）", "healthcare": "159938（广发全指医药ETF）", "coal": "515220（国泰中证煤炭ETF）"}[iid]} if not datum["funds"] else {})),
            "etf_current_warning": "已核对2026年三季报：未再披露汇金等具名持有人份额；达到20%披露线的仅有ETF联接基金或无投资者达到20%，不能据此推回汇金当前余额。2025年末份额不纳入当前合计。总份额下降不等于汇金持仓同比例下降。",
            "last_named_gross_snapshot": {"as_of": "2025-12-31", "denominator_est_yi": den, "direct_core_yi": dc, "etf_core_yi": core_etf, "total_core_yi": dc + core_etf, "core_ratio_pct": 100 * (dc + core_etf) / den, "direct_broad_yi": db, "etf_broad_yi": broad_etf, "total_broad_yi": db + broad_etf, "broad_ratio_pct": 100 * (db + broad_etf) / den},
        }
    (DATA / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["indices"], ensure_ascii=False, indent=2))

if __name__ == "__main__": main()
