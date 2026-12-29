"""Daily valuation scan, probability estimates, report generation and SMTP delivery."""
from __future__ import annotations

import argparse
import html
import json
import os
import socket
import struct
import smtplib
import sys
import time
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd

from .settings import ROOT, email_settings, load_config, load_env
from .probability import forward_frequencies
from .national_team import for_index as national_for_index, load_report as load_national_report, render_html as render_national_html, render_text as render_national_text
from .refresh_national import attach_daily as attach_national_daily

sys.path.insert(0, str(ROOT / "analysis"))
import graham_backtest as gb  # noqa: E402
import multi_index_graham as mg  # noqa: E402
import extended_indices_graham as ex  # noqa: E402
import new_four_indices as nf  # noqa: E402
import coal_index_graham as coal  # noqa: E402


MONITOR = ROOT / "data" / "monitor"
CACHE = MONITOR / "cache"
REPORTS = ROOT / "reports" / "monitor"
STATE_PATH = ROOT / "state" / "monitor_state.json"
ASSESSMENTS_PATH = ROOT / "config" / "gi_r_assessments.json"
METRICS = ["pe", "pb", "graham_multiple", "graham_index"]


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp"); tmp.write_text(text, encoding="utf-8"); os.replace(tmp, path)


def _latest_delivery_state() -> dict[str, Any]:
    """Read delivery state from latest main, not only this run's fixed checkout SHA.

    Several independent triggers can be queued for the same report. The first
    one commits state to main; later runs may still have the older event SHA.
    A cache-busted public raw read prevents those runs from sending duplicates.
    """
    repo = os.getenv("GITHUB_REPOSITORY", "erwa9962/-")
    url = f"https://raw.githubusercontent.com/{repo}/main/state/monitor_state.json?delivery_check={time.time_ns()}"
    try:
        with urlopen(Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "valuation-monitor-delivery-guard"}), timeout=15) as resp:
            data = json.load(resp)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        print(f"Latest remote delivery state unavailable: {type(exc).__name__}")
        return {}


def _bond_yield_for(date: pd.Timestamp, fallback: float, field: str = "EMM00166466") -> float:
    path = CACHE / "cn_bond_recent.json"
    if not path.exists():
        return fallback
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
        pairs = []
        for r in rows:
            y = pd.to_numeric(r.get(field), errors="coerce")
            if pd.notna(y) and y > 0:
                pairs.append((pd.to_datetime(str(r.get("SOLAR_DATE"))[:10]), float(y)))
        eligible = [(d, y) for d, y in pairs if d <= date]
        return sorted(eligible)[-1][1] if eligible else fallback
    except Exception:
        return fallback


def _recompute_feature_row(val: pd.DataFrame, idx: int) -> None:
    row = val.loc[idx]
    val.loc[idx, "eps_ttm"] = row["close"] / row["pe"] if pd.notna(row["close"]) else np.nan
    val.loc[idx, "bps"] = row["close"] / row["pb"] if pd.notna(row["close"]) else np.nan
    val.loc[idx, "graham_number"] = np.sqrt(22.5 * row["eps_ttm"] * row["bps"]) if pd.notna(row["eps_ttm"]) and pd.notna(row["bps"]) else np.nan
    val.loc[idx, "price_to_graham"] = row["close"] / row["graham_number"] if pd.notna(row["graham_number"]) else np.nan
    val.loc[idx, "graham_multiple"] = np.sqrt(row["pe"] * row["pb"] / 22.5)
    val.loc[idx, "earnings_yield_pct"] = 100.0 / row["pe"]
    val.loc[idx, "graham_index"] = row["earnings_yield_pct"] / row["cn_10y"]
    val.loc[idx, "implied_roe_pct"] = row["pb"] / row["pe"] * 100.0
    for col in METRICS:
        vals = val[col].to_numpy(float)
        val.loc[idx, col + "_pct"] = 100.0 * np.count_nonzero(vals[: idx + 1] <= vals[idx]) / (idx + 1)
    val.loc[idx, "history_count"] = idx + 1


def _attach_current(val: pd.DataFrame, current_path: Path, bond_field: str = "EMM00166466") -> pd.DataFrame:
    """Append today's Danjuan snapshot to the weekly research series in memory."""
    if not current_path.exists():
        return val
    try:
        detail = json.loads(current_path.read_text(encoding="utf-8"))["detail"]
        ts = pd.to_datetime(int(detail["ts"]), unit="ms", utc=True).tz_convert("Asia/Shanghai").tz_localize(None).normalize().astype("datetime64[ns]")
        pe, pb = float(detail["pe"]), float(detail["pb"])
        if pe <= 0 or pb <= 0:
            return val
    except Exception:
        return val
    val = val.copy(); last_date = val["date"].iloc[-1]
    if ts < last_date:
        return val
    if ts == last_date:
        idx = len(val) - 1
    else:
        idx = len(val)
        new = {c: np.nan for c in val.columns if c != "date"}
        new.update({"date": ts, "close": float(val["close"].iloc[-1]), "cn_10y": _bond_yield_for(ts, float(val["cn_10y"].iloc[-1]), bond_field)})
        val.loc[idx, "date"] = ts
        for c, v in new.items():
            if c != "date": val.loc[idx, c] = v
    val.loc[idx, "pe"] = pe; val.loc[idx, "pb"] = pb
    val = val.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    idx = len(val) - 1
    val.loc[idx, "date"] = pd.Timestamp(ts); val.loc[idx, "pe"] = pe; val.loc[idx, "pb"] = pb
    if pd.isna(val.loc[idx, "cn_10y"]): val.loc[idx, "cn_10y"] = _bond_yield_for(ts, 1.55, bond_field)
    elif bond_field != "EMM00166466": val.loc[idx, "cn_10y"] = _bond_yield_for(ts, float(val.loc[idx, "cn_10y"]), bond_field)
    if pd.isna(val.loc[idx, "close"]): val.loc[idx, "close"] = float(val.loc[idx - 1, "close"])
    _recompute_feature_row(val, idx)
    return val


def load_index(key: str, offline: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    if key == "chinext":
        _, px, val = gb.load_market_data("total")
    elif key == "hktech":
        _, px, val = ex.load_hktech()
    elif key in {"dividend_lowvol", "consumer_leaders", "sp500", "nasdaq100"}:
        px, val, _ = nf.load({"dividend_lowvol": "lowvol", "consumer_leaders": "consumption"}.get(key, key))
    elif key == "coal":
        px, val = coal.load()
    else:
        _, px, val = mg.load_index(key)
    if key not in {"hktech", "consumer_leaders"}:
        val = _attach_current(val, CACHE / f"{key}_current.json", "EMG00001310" if key in {"sp500", "nasdaq100"} else "EMM00166466")
    return px, val


def analyze(index: dict, px: pd.DataFrame, val: pd.DataFrame, cfg: dict, previous_state: str | None) -> dict[str, Any]:
    mode = index["mode"]; min_obs = 52 if mode == "percentile" else 0
    rule = gb.Rule(index["champion_family"], index["metric"], index["direction"], float(index["buy"]), float(index["sell"]), mode, min_obs)
    targets = gb.targets_for(val, rule); state = int(targets[-1]); row = val.iloc[-1]
    value = float(row[index["metric"] + "_pct"] if mode == "percentile" else row[index["metric"]])
    buy, sell = float(index["buy"]), float(index["sell"])
    direction = index["direction"]
    progress = (value - buy) / (sell - buy) * 100.0 if direction == "low_cheap" else (buy - value) / (buy - sell) * 100.0
    in_buy = value <= buy if direction == "low_cheap" else value >= buy
    in_sell = value >= sell if direction == "low_cheap" else value <= sell
    zone = "buy" if in_buy else "sell" if in_sell else "middle"
    zone_label = {"buy": "买入区", "sell": "卖出区", "middle": "中间观察区"}[zone]
    curve, blotter = gb.daily_curve(px, val, targets)
    model = gb.metrics(curve, blotter)
    probability = forward_frequencies(val, px, index["metric"], direction, cfg["probability"])
    assessments = []
    rules_for_assessments = json.loads(ASSESSMENTS_PATH.read_text(encoding="utf-8"))["indices"][index["id"]]
    for metric_key in ["graham_index", "graham_multiple"]:
        a = rules_for_assessments[metric_key]; mode_a = a["mode"]
        rule_a = gb.Rule("GI/R补充评估", metric_key, a["direction"], float(a["buy"]), float(a["sell"]), mode_a, 52 if mode_a == "percentile" else 0)
        targets_a = gb.targets_for(val, rule_a); state_a = int(targets_a[-1])
        value_a = float(row[metric_key + ("_pct" if mode_a == "percentile" else "")])
        buy_a, sell_a = float(a["buy"]), float(a["sell"])
        if a["direction"] == "low_cheap":
            progress_a = (value_a - buy_a) / (sell_a - buy_a) * 100.0
            zone_a = "buy" if value_a <= buy_a else "sell" if value_a >= sell_a else "middle"
        else:
            progress_a = (buy_a - value_a) / (buy_a - sell_a) * 100.0
            zone_a = "buy" if value_a >= buy_a else "sell" if value_a <= sell_a else "middle"
        assessments.append({"metric": metric_key, "label": a["metric_label"], "value": value_a, "buy": buy_a, "sell": sell_a,
                            "mode": mode_a, "direction": a["direction"], "progress_pct": progress_a, "zone": zone_a,
                            "zone_label": {"buy": "买入区", "sell": "卖出区", "middle": "中间观察区"}[zone_a],
                            "state": str(state_a), "state_label": "持仓" if state_a else "空仓",
                            "hist_cagr": a["hist_cagr"], "hist_mdd": a["hist_mdd"], "wins": a["wins"], "round_trips": a["round_trips"]})
    event = "INITIAL" if previous_state is None else "BUY" if previous_state == "0" and state == 1 else "SELL" if previous_state == "1" and state == 0 else "NONE"
    return {
        "id": index["id"], "name": index["name"], "code": index["code"], "market": index["market"], "role": index["role"],
        "as_of": str(row["date"].date()), "pe": float(row["pe"]), "pb": float(row["pb"]), "r": float(row["graham_multiple"]),
        "gi": float(row["graham_index"]), "roe_implied_pct": float(row["implied_roe_pct"]),
        "metric": index["metric"], "metric_label": index["metric_label"], "value": value, "buy": buy, "sell": sell,
        "direction": direction, "mode": mode, "rule_label": index["rule_label"], "champion_family": index["champion_family"],
        "state": str(state), "state_label": "持仓" if state else "空仓", "zone": zone, "zone_label": zone_label,
        "progress_pct": progress, "distance_buy_pct": abs(value / buy - 1.0) * 100.0, "distance_sell_pct": abs(value / sell - 1.0) * 100.0,
        "value_above_buy": value > buy, "event": event, "probability": probability,
        "model_history": {"round_trips": model["round_trips"], "wins": model["wins"], "win_rate": model["win_rate"],
                          "backtest_cagr": model["cagr"], "backtest_max_drawdown": model["max_drawdown"], "exposure": model["calendar_exposure"]},
        "assessments": assessments, "note": index["note"],
    }


def _pct(x: float | None) -> str:
    return "—" if x is None or not np.isfinite(x) else f"{x * 100:.1f}%"


def render_html(records: list[dict], cfg: dict, as_of: str) -> str:
    css = """body{margin:0;background:#f3f5f7;color:#17202a;font:14px/1.55 -apple-system,BlinkMacSystemFont,'Segoe UI','Microsoft YaHei',sans-serif}.wrap{max-width:980px;margin:0 auto;padding:22px}.top{background:#102a43;color:#fff;padding:22px 26px;border-radius:14px}.top h1{margin:0 0 5px;font-size:23px}.muted{color:#627d98}.top .muted{color:#bcccdc}.cards{display:block}.card{background:#fff;border:1px solid #d9e2ec;border-radius:12px;margin:15px 0;padding:18px 20px}.head{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px}.head h2{margin:0;font-size:19px}.badge{display:inline-block;border-radius:999px;padding:3px 10px;font-weight:700;font-size:12px;margin-left:6px}.buy{background:#d9f7e8;color:#087443}.sell{background:#fee4e2;color:#b42318}.middle{background:#fff4db;color:#8a4b08}.neutral{background:#e5ebf1;color:#334e68}.grid{display:grid;grid-template-columns:repeat(4,minmax(120px,1fr));gap:9px;margin:12px 0}.box{background:#f7f9fb;border-radius:8px;padding:9px 10px}.box b{display:block;font-size:17px;color:#102a43}.box span{font-size:11px;color:#627d98}.bar{height:9px;background:#e6edf3;border-radius:9px;overflow:hidden;margin:7px 0}.bar i{display:block;height:100%;background:#2f80ed}table{border-collapse:collapse;width:100%;margin:8px 0 3px}th,td{padding:7px 8px;border-bottom:1px solid #e6edf3;text-align:right;vertical-align:top}th:first-child,td:first-child{text-align:left}th{font-size:12px;color:#52606d;font-weight:600}.small{font-size:12px;color:#627d98}.warn{background:#fff8e6;border-left:4px solid #f0b429;padding:10px 12px;border-radius:6px;margin-top:12px}.footer{padding:18px 4px;color:#627d98;font-size:12px}.events{background:#fff;border-radius:12px;padding:15px 20px;margin:15px 0;border:1px solid #d9e2ec}@media(max-width:700px){.grid{grid-template-columns:repeat(2,1fr)}.wrap{padding:10px}.card{padding:14px}.top{padding:18px}}"""
    new_events = [r for r in records if r["event"] in ("BUY", "SELL")]
    buys = [r for r in records if r["zone"] == "buy"]; sells = [r for r in records if r["zone"] == "sell"]
    ev = "未发现新跨线信号" if not new_events else "；".join(f"{r['name']}：{ '买入信号' if r['event']=='BUY' else '卖出信号'}" for r in new_events)
    h = [f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><style>{css}</style></head><body><div class='wrap'>"]
    h.append(f"<div class='top'><h1>价值投资估值监测日报</h1><div class='muted'>估值数据截至 {html.escape(as_of)} · 北京时间收盘后自动计算 · 历史规则监测，不构成投资建议</div></div>")
    h.append(f"<div class='events'><b>今日摘要：</b>{html.escape(ev)}。<br><span class='small'>买入区内 {len(buys)} 只；卖出区内 {len(sells)} 只；其余处于规则中间区。首次运行只建立基线，不把已持续数周的状态误报为新信号。</span></div><div class='cards'>")
    for r in records:
        badge_cls = r["zone"] if r["zone"] in ("buy", "sell") else "middle"
        state_text = "长期持有优先" if r["role"] == "hold_preferred" else r["state_label"]
        event_badge = "" if r["event"] not in ("BUY", "SELL") else f"<span class='badge {'buy' if r['event']=='BUY' else 'sell'}'>NEW {r['event']}</span>"
        barw = min(100.0, max(0.0, r["progress_pct"]))
        relation = "高于" if r["value_above_buy"] else "低于"
        h.append(f"<div class='card'><div class='head'><div><h2>{html.escape(r['name'])} <span class='small'>{html.escape(r['market'])} · {html.escape(r['code'])}</span></h2></div><div><span class='badge neutral'>{html.escape(state_text)}</span><span class='badge {badge_cls}'>{html.escape(r['zone_label'])}</span>{event_badge}</div></div>")
        h.append(f"<div class='small' style='margin-top:6px'>监测规则：{html.escape(r['rule_label'])}　｜　数据日：{r['as_of']}　｜　历史冠军：{html.escape(r['champion_family'])}</div>")
        h.append(f"<div class='grid'><div class='box'><span>{html.escape(r['metric_label'])}现值</span><b>{r['value']:.4f}</b></div><div class='box'><span>买入线</span><b>{r['buy']:.4f}</b></div><div class='box'><span>卖出线</span><b>{r['sell']:.4f}</b></div><div class='box'><span>区间位置</span><b>{r['progress_pct']:.1f}%</b></div></div>")
        h.append(f"<div class='bar'><i style='width:{barw:.1f}%'></i></div><div class='small'>0%=买入线，100%=卖出线；负数表示比买入线更便宜，&gt;100%表示比卖出线更贵。当前值{relation}买入线约 {r['distance_buy_pct']:.1f}%，距卖出线约 {r['distance_sell_pct']:.1f}%。</div>")
        h.append(f"<div class='small' style='margin:8px 0'>PE-TTM <b>{r['pe']:.2f}</b>　·　PB <b>{r['pb']:.2f}</b>　·　R <b>{r['r']:.3f}</b>　·　GI <b>{r['gi']:.3f}</b>　·　隐含ROE <b>{r['roe_implied_pct']:.2f}%</b></div>")
        h.append("<div style='margin-top:12px'><b>GI / R 补充评估</b><div class='small' style='margin:3px 0 5px'>使用与主日报同一数据源的回测最优阈值；0%=买入线，100%=卖出线，负值比买线更便宜，&gt;100%比卖线更贵。</div><table><thead><tr><th>评估指标</th><th>现值</th><th>买入线 / 卖出线</th><th>当前评估</th><th>规则状态</th><th>区间位置</th><th>同源历史回测</th></tr></thead><tbody>")
        for a in r["assessments"]:
            abadge = "buy" if a["zone"] == "buy" else "sell" if a["zone"] == "sell" else "middle"
            h.append(f"<tr><td><b>{html.escape(a['label'])}</b></td><td><b>{a['value']:.4f}</b></td><td>{a['buy']:.4f} / {a['sell']:.4f}</td><td><span class='badge {abadge}'>{a['zone_label']}</span></td><td>{a['state_label']}</td><td><b>{a['progress_pct']:.1f}%</b></td><td>年化{_pct(a['hist_cagr'])} · 回撤{_pct(a['hist_mdd'])} · {a['wins']}/{a['round_trips']}盈利</td></tr>")
        h.append("</tbody></table></div>")
        h.append(render_national_html(r["national"]))
        h.append("<table><thead><tr><th>若现在买入并持有</th><th>历史同估值档上涨</th><th>下跌</th><th>持平</th><th>样本数</th><th>中位净收益</th><th>经验置信度</th></tr></thead><tbody>")
        for z in r["probability"]["horizons"]:
            h.append(f"<tr><td>{html.escape(z['label'])}<br><span class='small'>{z['sessions']}个交易日</span></td><td><b>{_pct(z['p_up'])}</b></td><td>{_pct(z['p_down'])}</td><td>{_pct(z['p_flat'])}</td><td>{z['n']}</td><td>{_pct(z['median_net_return'])}</td><td>{z['confidence']}</td></tr>")
        h.append("</tbody></table>")
        prob = r["probability"]; mh = r["model_history"]
        wr = _pct(mh["win_rate"]) if mh["round_trips"] else "—"
        h.append(f"<div class='small'>概率口径：每个历史时点只使用当时已知数据计算扩展历史便宜度分位，再按便宜到贵分为10档；取与当前同一档的周度样本，模拟次日收盘买入并持有，已扣双边约0.10%成本。当前为{prob['bucket_label']}（0最便宜，便宜度分位{prob['cheap_score_pct']:.1f}）。历史模型完成{mh['round_trips']}次往返、盈利{mh['wins']}次，样本胜率{wr}；回测年化{_pct(mh['backtest_cagr'])}、最大回撤{_pct(mh['backtest_max_drawdown'])}。</div>")
        h.append(f"<div class='warn'><b>模型提示：</b>{html.escape(r['note'])}</div></div>")
    h.append("</div><div class='footer'>重要说明：①“上涨/下跌概率”是历史重叠样本的经验频率，不是未来保证，也不是统计置信区间内的真实概率；样本数虽可能很多，但周度重叠、同一轮行情只算少数独立事件。②最高盈利率阈值来自同一段历史网格搜索，存在事后选参和过拟合风险。③中证红利没有择时规则跑赢长期持有，因此只展示战术观察档，不建议据此清仓。④科创50与港股通科技历史不足十年，科创50冠军仅一次交易，港股通科技估值历史来自第三方。⑤数据源可能延迟、改版或变更口径；请以公司公告、指数公司与基金法律文件为准。</div></div></body></html>")
    return "".join(h)


def render_text(records: list[dict], as_of: str) -> str:
    lines = [f"价值投资估值监测日报｜估值数据截至 {as_of}", ""]
    for r in records:
        lines.append(f"{r['name']}({r['code']})｜{r['state_label']}｜{r['zone_label']}｜{r['metric_label']}={r['value']:.4f}｜买线{r['buy']:.4f} 卖线{r['sell']:.4f}｜区间位置{r['progress_pct']:.1f}%")
        for a in r["assessments"]:
            lines.append(f"  {a['label']}：现值{a['value']:.4f}｜买线{a['buy']:.4f} 卖线{a['sell']:.4f}｜{a['zone_label']}｜规则{a['state_label']}｜区间位置{a['progress_pct']:.1f}%｜同源回测年化{_pct(a['hist_cagr'])}、回撤{_pct(a['hist_mdd'])}、{a['wins']}/{a['round_trips']}笔盈利")
        lines.extend(render_national_text(r["national"]))
        hs = r["probability"]["horizons"]
        lines.append("  " + "；".join(f"{h['label']}上涨{_pct(h['p_up'])}/下跌{_pct(h['p_down'])}/n={h['n']}" for h in hs))
    lines += ["", "仅为历史统计与模型监测，不构成投资建议。详见HTML版。"]
    return "\n".join(lines)


def _socks5_socket(proxy_host: str, proxy_port: int, target_host: str, target_port: int, timeout: int = 30) -> socket.socket:
    """Open a no-auth SOCKS5 tunnel (for local Clash/Mihomo smoke tests only)."""
    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    try:
        sock.settimeout(timeout); sock.sendall(b"\x05\x01\x00")
        if sock.recv(2) != b"\x05\x00": raise RuntimeError("SOCKS5 proxy rejected no-auth handshake")
        host = target_host.encode("idna")
        sock.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + struct.pack("!H", target_port))
        head = sock.recv(4)
        if len(head) < 4 or head[0] != 5 or head[1] != 0:
            raise RuntimeError("SOCKS5 CONNECT failed")
        if head[3] == 1: sock.recv(4 + 2)
        elif head[3] == 3:
            n = sock.recv(1)[0]; sock.recv(n + 2)
        elif head[3] == 4: sock.recv(16 + 2)
        return sock
    except Exception:
        sock.close(); raise


class _SocksSMTP(smtplib.SMTP):
    def __init__(self, proxy_host: str, proxy_port: int, timeout: int = 30):
        self._proxy_host, self._proxy_port = proxy_host, proxy_port
        super().__init__(timeout=timeout)

    def _get_socket(self, host, port, timeout):
        return _socks5_socket(self._proxy_host, self._proxy_port, host, port, int(timeout or 30))


def send_email(subject: str, html_body: str, text_body: str, cfg: dict) -> None:
    e = email_settings(cfg)
    missing = [k for k in ["smtp_host", "username", "password", "sender"] if not e.get(k)] + ([] if e.get("recipients") else ["recipients"])
    if missing:
        raise RuntimeError("邮件配置不完整：" + ", ".join(missing) + "。请填写 config/monitor.json 或 .env.monitor。")
    msg = EmailMessage(); msg["Subject"] = subject; msg["From"] = formataddr(("价投监测", e["sender"])); msg["To"] = ", ".join(e["recipients"]); msg["Message-ID"] = make_msgid()
    msg.set_content(text_body); msg.add_alternative(html_body, subtype="html")
    security = e["security"]
    if security == "ssl":
        with smtplib.SMTP_SSL(e["smtp_host"], e["smtp_port"], timeout=30) as smtp: smtp.login(e["username"], e["password"]); smtp.send_message(msg)
    else:
        if e.get("proxy_host") and e.get("proxy_port"):
            smtp_cm = _SocksSMTP(e["proxy_host"], e["proxy_port"], timeout=30)
        else:
            smtp_cm = smtplib.SMTP(e["smtp_host"], e["smtp_port"], timeout=30)
        with smtp_cm as smtp:
            if not getattr(smtp, "sock", None):
                smtp._host = e["smtp_host"]
                smtp.connect(e["smtp_host"], e["smtp_port"])
            if security == "starttls": smtp.starttls()
            smtp.login(e["username"], e["password"]); smtp.send_message(msg)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--offline", action="store_true", help="use cached raw data, no network refresh")
    ap.add_argument("--dry-run", action="store_true", help="write HTML/JSON only; never send or update state")
    ap.add_argument("--force-send", action="store_true", help="send even if latest valuation date is not today")
    args = ap.parse_args(argv); load_env(); cfg = load_config()
    if not args.offline:
        from . import refresh_live
        print("Refreshing public valuation snapshots and total-return histories..."); refresh_live.main([])
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {"indices": {}}
    national_report = attach_national_daily(load_national_report(), state.get("national_team_daily"), online=not args.offline)
    daily_national = {iid: n["daily"] for iid, n in national_report["indices"].items() if n.get("daily")}
    print(f"National-team daily estimate: {', '.join(iid + '=' + d.get('status', '?') + '/' + str(d.get('as_of', '?')) for iid, d in daily_national.items())}")
    records = []
    for index in cfg["indices"]:
        px, val = load_index(index["id"], offline=args.offline)
        prev = state.get("indices", {}).get(index["id"], {}).get("state")
        record = analyze(index, px, val, cfg, prev)
        record["national"] = national_for_index(national_report, index["id"], index["market"])
        records.append(record)
    as_of = max(r["as_of"] for r in records); today = pd.Timestamp.now(tz="Asia/Shanghai").date().isoformat()
    html_body = render_html(records, cfg, as_of); text_body = render_text(records, as_of)
    REPORTS.mkdir(parents=True, exist_ok=True); html_path = REPORTS / f"daily_{as_of}.html"; atomic_write(html_path, html_body)
    payload = {"as_of": as_of, "generated_at": pd.Timestamp.now(tz="Asia/Shanghai").isoformat(), "records": records}; atomic_write(REPORTS / "latest.json", json.dumps(payload, ensure_ascii=False, indent=2, default=lambda z: None))
    print(text_body); print("HTML:", html_path)
    if args.dry_run:
        print("DRY RUN: email not sent; state not changed."); return 0
    remote_state = _latest_delivery_state() if not args.offline and not args.force_send else {}
    sent_as_of = remote_state.get("last_sent_as_of") or state.get("last_sent_as_of")
    if sent_as_of == as_of and not args.force_send:
        print(f"Report for {as_of} was already delivered; scheduled retry skipped. Use --force-send for a deliberate resend."); return 0
    if as_of != today and not args.force_send:
        print(f"All valuation snapshots are stale (latest {as_of}, today {today}); no email sent. Use --force-send to override."); return 0
    new = [r for r in records if r["event"] in ("BUY", "SELL")]
    prefix = cfg["email"].get("subject_prefix", "[价投监测]")
    subject = f"{prefix} {as_of} 收盘估值监测 | " + ("、".join(f"{r['name']}新{'买' if r['event']=='BUY' else '卖'}信号" for r in new) if new else "无新跨线信号")
    send_email(subject, html_body, text_body, cfg)
    # Snapshot only currently configured indices; removed watchlist entries do
    # not linger in the persisted state file.
    # Preserve any newer signal baseline already committed by another trigger
    # for this same valuation date; delivery metadata always advances here.
    merged_state = dict(remote_state) if remote_state.get("last_sent_as_of") == as_of else dict(state)
    state = merged_state
    state["indices"] = {r["id"]: {"state": r["state"], "as_of": r["as_of"], "last_event": r["event"], "metric": r["metric"], "value": r["value"]} for r in records}
    state["national_team_daily"] = daily_national
    state["last_sent_as_of"] = as_of; state["updated_at"] = pd.Timestamp.now(tz="Asia/Shanghai").isoformat()
    atomic_write(STATE_PATH, json.dumps(state, ensure_ascii=False, indent=2)); print("Email sent and state updated."); return 0


if __name__ == "__main__":
    raise SystemExit(main())
