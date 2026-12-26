"""Research for the four indices entering the daily report.

Low-vol dividend: Danjuan weekly PE/PB + official H20269 total return.
Consumer leaders: xushilu daily PE/PB sampled weekly + official H21068 TRI.
S&P 500 / Nasdaq-100: Danjuan weekly PE/PB + Tencent price index with constant
current dividend yield accrued as a total-return proxy; GI uses US 10Y yield.
"""
from __future__ import annotations

import json
from dataclasses import asdict

import numpy as np
import pandas as pd

import graham_backtest as gb
import multi_index_graham as mg
from chinext_full_history import fast_trade_stats


RAW=gb.RAW; OUT=gb.ROOT/"reports"/"new_four_indices"


def derive(val, px):
    val=val.sort_values("date").reset_index(drop=True).copy(); val["eps_ttm"]=val.close/val.pe; val["bps"]=val.close/val.pb; val["graham_number"]=np.sqrt(22.5*val.eps_ttm*val.bps); val["price_to_graham"]=val.close/val.graham_number; val["graham_multiple"]=np.sqrt(val.pe*val.pb/22.5); val["earnings_yield_pct"]=100/val.pe; val["graham_index"]=val.earnings_yield_pct/val.cn_10y; val["implied_roe_pct"]=val.pb/val.pe*100
    for c in ["pe","pb","graham_multiple","graham_index"]:
        a=val[c].to_numpy(float); val[c+"_pct"]=[100*np.count_nonzero(a[:i+1]<=x)/(i+1) for i,x in enumerate(a)]
    val["history_count"]=np.arange(1,len(val)+1); td=px.index.to_numpy(); idx=np.searchsorted(td,val.date.to_numpy(),side="right"); val["exec_idx"]=idx; val["exec_date"]=pd.NaT; ok=idx<len(px); val.loc[ok,"exec_date"]=td[idx[ok]]; val["exec_close"]=np.nan; val.loc[ok,"exec_close"]=px.close.to_numpy()[idx[ok]]; return val


def leg(prefix,metric,code):
    obj=json.loads((RAW/f"{prefix}_{code.lower()}_{metric}.json").read_text(encoding="utf-8"))["data"][f"index_eva_{metric}_growths"]; f=pd.DataFrame(obj); f["date"]=pd.to_datetime(f.ts,unit="ms",utc=True).dt.tz_convert("Asia/Shanghai").dt.tz_localize(None).dt.normalize().astype("datetime64[ns]"); return f[["date",metric]]


def csi_px(filename,start="2016-01-01"):
    f=pd.DataFrame(json.loads((RAW/filename).read_text(encoding="utf-8"))["data"]); f["date"]=pd.to_datetime(f.tradeDate,format="%Y%m%d").astype("datetime64[ns]"); f["close"]=pd.to_numeric(f.close,errors="coerce"); f=f[(f.date>=pd.Timestamp(start))&f.close.notna()].sort_values("date").set_index("date"); p=pd.DataFrame({"close":f.close.astype(float)}); p["open"]=p.close;p["high"]=p.close;p["low"]=p.close;p["volume"]=0.; return p


def bonds(col):
    b=pd.DataFrame(json.loads((RAW/"eastmoney_cn_bond_yield.json").read_text(encoding="utf-8"))["rows"]);b["date"]=pd.to_datetime(b.date).astype("datetime64[ns]");b[col]=pd.to_numeric(b[col],errors="coerce").where(lambda x:x>0);return b.set_index("date").sort_index()[[col]].ffill()


def load(key):
    if key=="lowvol":
        px=csi_px("csindex_h20269_daily.json"); v=leg("danjuan","pe","CSIH30269").merge(leg("danjuan","pb","CSIH30269"),on="date"); v["close"]=pd.merge_asof(v[["date"]],px[["close"]].reset_index(),on="date",direction="backward",allow_exact_matches=True)["close"].values; v["cn_10y"]=pd.merge_asof(v[["date"]],bonds("cn_10y"),left_on="date",right_index=True,allow_exact_matches=True,direction="backward")["cn_10y"].values; return px,derive(v,px),{"source":"Danjuan weekly PE/PB 10y","return":"official H20269 total return"}
    if key=="consumption":
        px=csi_px("csindex_h21068_daily.json","2021-01-01"); parts=[]
        for metric,name in [("pe_ttm","pe"),("pb","pb")]:
            z=json.loads((RAW/f"xushilu_931068_{metric}_10y.json").read_text(encoding="utf-8"))["data"]["series"]; f=pd.DataFrame(z); f["date"]=pd.to_datetime(f.trade_date).astype("datetime64[ns]"); parts.append(f[["date","value"]].rename(columns={"value":name}))
        d=parts[0].merge(parts[1],on="date"); d["month"]=d.date.dt.to_period("W-FRI"); v=d.sort_values("date").groupby("month",as_index=False).tail(1).drop(columns="month").sort_values("date").reset_index(drop=True); v["close"]=pd.merge_asof(v[["date"]],px[["close"]].reset_index(),on="date",direction="backward",allow_exact_matches=True)["close"].values; v["cn_10y"]=pd.merge_asof(v[["date"]],bonds("cn_10y"),left_on="date",right_index=True,allow_exact_matches=True,direction="backward")["cn_10y"].values; return px,derive(v,px),{"source":"xushilu daily PE/PB -> weekly","return":"official H21068 total return"}
    code="sp500" if key=="sp500" else "ndx"; uscode="us.INX" if key=="sp500" else "us.NDX"; dy=.011 if key=="sp500" else .0051
    p=gb._load_tencent(uscode); px=p[["open","close","high","low","volume"]].copy(); factor=np.cumprod(np.full(len(px),1+(1+dy)**(1/252)-1)); px["close"]=px.close.astype(float)*factor
    v=leg("danjuan","pe",code.upper()).merge(leg("danjuan","pb",code.upper()),on="date"); v["close"]=pd.merge_asof(v[["date"]],p[["close"]].reset_index(),on="date",direction="backward",allow_exact_matches=True)["close"].values; v["cn_10y"]=pd.merge_asof(v[["date"]],bonds("us_10y"),left_on="date",right_index=True,allow_exact_matches=True,direction="backward")["us_10y"].values; return px,derive(v,px),{"source":"Danjuan weekly PE/PB 10y","return":f"Tencent {uscode} price index + {dy:.2%} annualized constant dividend accrual proxy; GI uses US 10Y"}


def run(key):
    out=OUT/key;out.mkdir(parents=True,exist_ok=True);px,v,meta=load(key);v=v.dropna(subset=["pe","pb","graham_multiple","graham_index","close","cn_10y"]).reset_index(drop=True)
    for c in ["pe","pb","graham_multiple","graham_index"]:
        a=v[c].to_numpy(float);v[c+"_pct"]=[100*np.count_nonzero(a[:i+1]<=x)/(i+1) for i,x in enumerate(a)]
    v.to_csv(out/"weekly_features.csv",index=False,encoding="utf-8-sig"); final=float(px.close.iloc[-1]); bc,bb=gb.daily_curve(px,v,np.ones(len(v),dtype=np.int8));bench=gb.metrics(bc,bb);bench["calendar_exposure"]=1.0;rules=mg.candidate_rules(v);rows=[]
    for i,r in enumerate(rules): rows.append(asdict(r)|fast_trade_stats(v,gb.targets_for(v,r),final)|{"rule_idx":i,"indicator":{"pe":"PE-TTM","pb":"PB","graham_multiple":"R","graham_index":"GI"}[r.metric]})
    grid=pd.DataFrame(rows);grid.to_csv(out/"all_rules.csv",index=False,encoding="utf-8-sig");profit=[];counts=[]
    for ind in ["PE-TTM","PB","R","GI"]:
        profit.append(grid[grid.indicator==ind].sort_values(["terminal_multiple","wins","rule_idx"],ascending=[False,False,True]).iloc[0].to_dict());counts.append(grid[(grid.indicator==ind)&(grid.terminal_multiple>1)].sort_values(["wins","terminal_multiple","win_rate","rule_idx"],ascending=[False,False,False,True]).iloc[0].to_dict())
    def detail(items,tag):
        zz=[]
        for row in items:
            rr=gb.Rule(row["family"],row["metric"],row["direction"],row["buy"],row["sell"],row["mode"],int(row["min_obs"]));c,b=gb.daily_curve(px,v,gb.targets_for(v,rr));m=gb.metrics(c,b);assert np.isclose(c.iloc[-1]/1e5,row["terminal_multiple"],rtol=1e-9);zz.append(m|{k:row[k] for k in ["indicator","family","mode","buy","sell","terminal_multiple","wins","losses","round_trips","signal_wins","signal_losses","win_rate","forced_close"]});b.to_csv(out/f"trades_{tag}_{row['indicator'].replace('-TTM','').lower()}.csv",index=False,encoding="utf-8-sig")
        return zz
    pd1=detail(profit,"profit");cd=detail(counts,"count");best_overall=max(pd1,key=lambda x:x["ending_value"]);summary={"key":key,"meta":meta,"observations":len(v),"start":str(v.date.iloc[0].date()),"end":str(v.date.iloc[-1].date()),"candidate_count":len(rules),"benchmark":bench,"latest":{c:float(v[c].iloc[-1]) for c in ["pe","pb","graham_multiple","graham_index","implied_roe_pct","cn_10y"]},"best_profit":pd1,"most_wins":cd,"overall_champion":best_overall};(out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2,default=lambda z:None),encoding="utf-8")
    print(f"\n== {key} == n={len(v)} {v.date.iloc[0].date()}..{v.date.iloc[-1].date()} rules={len(rules)} {meta['return']}")
    print(f"Benchmark ending={bench['ending_value']:,.0f} CAGR={bench['cagr']:.2%} MDD={bench['max_drawdown']:.2%}")
    cols=["indicator","mode","buy","sell","ending_value","cagr","max_drawdown","wins","losses","win_rate","signal_wins","signal_losses"]
    print("MAX PROFIT\n"+pd.DataFrame(pd1)[cols].round(4).to_string(index=False));print("MOST WINS\n"+pd.DataFrame(cd)[cols].round(4).to_string(index=False));print("OVERALL",best_overall["indicator"],best_overall["buy"],best_overall["sell"],best_overall["ending_value"])


if __name__=="__main__":
    for k in ["lowvol","consumption","sp500","ndx"]:run(k)
