"""Presentation of public-disclosure national-team holdings in the daily report."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = ROOT / "data" / "national_team" / "report.json"


def load_report() -> dict[str, Any]:
    return json.loads(ARTIFACT.read_text(encoding="utf-8"))


def for_index(report: dict[str, Any], index_id: str, market: str) -> dict[str, Any]:
    if index_id in report["indices"]:
        return report["indices"][index_id]
    return {"status": "not_applicable", "name": market, "reason": "该指数跟踪港/美市场证券，不属于中国国家队定期报告的持仓统计口径。"}


def _gap(value: float, peak: float) -> str:
    gap = value - peak
    if abs(peak) < 1e-12 and abs(value) < 1e-12:
        return "历史未检出"
    if gap > 0.0005:
        return f"高于峰值 {gap:.2f} 个百分点"
    if gap < -0.0005:
        return f"低于峰值 {abs(gap):.2f} 个百分点"
    return "处于峰值"


def render_html(n: dict[str, Any]) -> str:
    if n.get("status") == "not_applicable":
        return f"<div style='margin-top:12px'><b>国家队持仓</b> <span class='badge neutral'>不适用</span><div class='small' style='margin-top:4px'>{html.escape(n['reason'])}</div></div>"
    d, peak, gap, etf = n["direct"], n["direct_peak"], n["direct_peak_gap_pp"], n["etf"]
    h = ["<div style='margin-top:14px'><b>国家队持仓</b> <span class='badge neutral'>公开披露可识别下限</span> ", f"<span class='small'>直接持股报告期 {html.escape(d['report_date'])}</span>", "<div class='small' style='margin:3px 0 5px'>核心：证金、汇金投资、汇金资管、证金定制资管及具名的汇金单一计划；宽口径另含历史救市基金、社保、基本养老、诚通、国新及具名的诚通系ETF份额。分母为自由流通市值估算，金额单位亿元。</div>"]
    daily = n.get("daily")
    if daily:
        live = daily.get("status") == "live"
        badge = "<span class='badge buy'>每日收盘重估</span>" if live else f"<span class='badge middle'>{'沿用上次重估' if daily.get('status') == 'cached' else '日期待对齐'}</span>"
        h.append(f"<div style='background:#eef6ff;border-left:4px solid #2f80ed;padding:10px 12px;border-radius:6px;margin:9px 0'><b>每日重估｜{html.escape(str(daily.get('as_of', '')))}</b> {badge}")
        h.append(f"<table><thead><tr><th>当日估算口径</th><th>重估金额</th><th>占当日官方自由流通市值</th><th>与直接持股季度峰值之差</th></tr></thead><tbody><tr><td><b>核心口径</b></td><td><b>{daily['core_amount_yi']:,.2f}</b></td><td><b>{daily['core_ratio_pct']:.3f}%</b></td><td>{_gap(daily['core_ratio_pct'], peak['core']['core_ratio_pct'])}</td></tr><tr><td><b>宽口径</b></td><td><b>{daily['broad_amount_yi']:,.2f}</b></td><td><b>{daily['broad_ratio_pct']:.3f}%</b></td><td>{_gap(daily['broad_ratio_pct'], peak['broad']['broad_ratio_pct'])}</td></tr></tbody></table>")
        h.append(f"<div class='small'>方法：{html.escape(str(daily['disclosed_report_date']))} 已披露股数 × {html.escape(str(daily.get('quote_date') or daily['as_of']))} 最新价，金额单位亿元；分母采用{html.escape(str(daily['denominator_source']))}同日自由流通市值 {daily['denominator_yi']:,.2f}。价格覆盖 {daily['priced_stocks']} 只，缺失价回退报告市值 {daily['fallback_stocks']} 只。重估变化来自价格等市场变动，不代表国家队当日买卖，也没有新增未披露持仓。</div>")
        if daily.get("status") == "date_mismatch":
            h.append(f"<div class='warn'>官方分母日期 {html.escape(str(daily['as_of']))} 与行情日期 {html.escape(str(daily.get('quote_date')))} 不一致，本次数值仅作临时参考。</div>")
        if daily.get("cache_reason"):
            h.append(f"<div class='warn'>{html.escape(str(daily['cache_reason']))}</div>")
        h.append("</div>")
    h.append("<div class='small' style='margin-top:9px'><b>最近一期定期报告披露值</b>（持股数量的更新只发生在新的定期报告披露时）</div>")
    h.append("<table><thead><tr><th>口径</th><th>直接持股金额</th><th>占自由流通市值</th><th>2015年以来直接持股峰值</th><th>当前与峰值之差</th></tr></thead><tbody>")
    for cal, label in [("core", "核心口径"), ("broad", "宽口径")]:
        pk = peak[cal]
        peak_text = f"{pk[f'{cal}_ratio_pct']:.3f}%<br><span class='small'>{pk['report_date']}</span>"
        h.append(f"<tr><td><b>{label}</b></td><td><b>{d[f'{cal}_direct_yi']:,.2f}</b></td><td><b>{d[f'{cal}_ratio_pct']:.3f}%</b></td><td>{peak_text}</td><td>{_gap(d[f'{cal}_ratio_pct'], pk[f'{cal}_ratio_pct'])}</td></tr>")
    h.append("</tbody></table>")
    if etf["status"] == "named_annual_only":
        declines = "、".join(f"{f['fund_code']} {f['q3_vs_annual_total_shares_pct']:+.1f}%" for f in etf["funds"])
        h.append(f"<div class='small' style='margin-top:6px'><b>ETF具名余额（已过时，仅作历史参考）：</b>2025-12-31 核心 {etf['core_amount_yi']:,.2f}、宽口径 {etf['broad_amount_yi']:,.2f}；按各基金年报期末单位净值×具名份额重估。</div>")
        h.append(f"<div class='warn'><b>ETF当前余额不能确认：</b>{html.escape(n['etf_current_warning'])} 这些ETF的2026年三季报总份额较2025年末变化：{declines}；这是基金总份额，不是国家队持仓变化。</div>")
        s = n["last_named_gross_snapshot"]
        h.append(f"<div class='small' style='margin-top:6px'><b>最近一次股票和ETF都能按具名披露还原：</b>{s['as_of']} 核心合计 {s['total_core_yi']:,.2f}、约占 {s['core_ratio_pct']:.3f}%；宽口径合计 {s['total_broad_yi']:,.2f}、约占 {s['broad_ratio_pct']:.3f}%。仅作历史锚点，不能当作今天或2026Q3的合计。</div>")
    else:
        checked = etf.get("checked_negative_funds", "追踪ETF")
        h.append(f"<div class='small' style='margin-top:6px'><b>ETF：</b>已核验的 {html.escape(str(checked))} 年报刊载的前十大持有人中未检出上述主体，可识别下限记为0；未进入前十名的份额及未逐一列示的基金未公开，不能据此断定真实为零。</div>")
    h.append("<div class='small' style='margin-top:6px'>口径限制：历史峰值仅比较“直接持股”这一连续口径；ETF只在年报具名，完整历史峰值暂不能可靠还原。分子来自上市公司/基金定期报告（东方财富按报告期汇总）；历史分母用中证/国证官方当前自由流通市值按官方点位缩放估算，历史成分按最新名单回看，含调样、股本及披露覆盖偏差；加总ETF是名义金额合计，不是穿透后的持股所有权比例。</div></div>")
    return "".join(h)


def render_text(n: dict[str, Any]) -> list[str]:
    if n.get("status") == "not_applicable":
        return [f"  国家队持仓：不适用（{n['reason']}）"]
    d, peak, etf = n["direct"], n["direct_peak"], n["etf"]
    lines = []
    daily = n.get("daily")
    if daily:
        state = "每日收盘重估" if daily.get("status") == "live" else "沿用上次重估" if daily.get("status") == "cached" else "日期待对齐"
        lines.append(f"  国家队{state}（{daily['as_of']}）：核心{daily['core_amount_yi']:,.2f}亿元/占{daily['core_ratio_pct']:.3f}%/{_gap(daily['core_ratio_pct'], peak['core']['core_ratio_pct'])}；宽口径{daily['broad_amount_yi']:,.2f}亿元/占{daily['broad_ratio_pct']:.3f}%/{_gap(daily['broad_ratio_pct'], peak['broad']['broad_ratio_pct'])}。已披露股数×最新价的重估，不代表当日买卖。")
    for cal, label in [("core", "核心"), ("broad", "宽口径")]:
        pk = peak[cal]
        lines.append(f"  国家队{label}直接持股（{d['report_date']}）：{d[f'{cal}_direct_yi']:,.2f}亿元，占估算自由流通市值{d[f'{cal}_ratio_pct']:.3f}%；直接持股历史峰值{pk[f'{cal}_ratio_pct']:.3f}%（{pk['report_date']}），当前{_gap(d[f'{cal}_ratio_pct'], pk[f'{cal}_ratio_pct'])}")
    if etf["status"] == "named_annual_only":
        s = n["last_named_gross_snapshot"]
        lines.append(f"  ETF具名披露仅到2025-12-31（核心{etf['core_amount_yi']:,.2f}/宽{etf['broad_amount_yi']:,.2f}亿元），2026三季报不再具名披露，不计入当前合计；最近完整具名合计为核心{s['total_core_yi']:,.2f}亿元/{s['core_ratio_pct']:.3f}%、宽{s['total_broad_yi']:,.2f}亿元/{s['broad_ratio_pct']:.3f}%，仅作历史锚点。")
    else:
        lines.append("  ETF：已核验的年报前十大持有人中未检出上述主体，可识别下限为0；前十名之外未公开，不等于真实为零。")
    lines.append("  国家队口径为公开披露可识别下限，非官方全量；历史分母及成分回看为估算，详见HTML版。")
    return lines
