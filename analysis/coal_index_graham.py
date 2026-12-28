"""CSI Coal (399998): same weekly Graham-style grid search as other A-share indices.

Valuation: Danjuan weekly PE-TTM/PB. Return vehicle: official CSI Coal total
return index H20596. Signals execute at next trading session's close, 5 bp cost.
"""
from __future__ import annotations
import argparse, json
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd

import graham_backtest as gb
import multi_index_graham as mg

ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data'/'raw'; OUT=ROOT/'reports'/'coal_index'
CFG={'name':'中证煤炭','price_code':'sz399998','dj_code':'SZ399998','tri_code':'H20596','tri_file':'csindex_h20596_daily.json'}

def load():
    px=pd.DataFrame(json.loads((RAW/CFG['tri_file']).read_text(encoding='utf-8'))['data']); px['date']=pd.to_datetime(px.tradeDate,format='%Y%m%d').astype('datetime64[ns]'); px['close']=pd.to_numeric(px.close,errors='coerce'); px=px.dropna(subset=['close']).drop_duplicates('date').set_index('date').sort_index(); px=px[px.close>0][['close']].copy(); px['open']=px.close; px['high']=px.close; px['low']=px.close; px['volume']=0.0
    def leg(metric):
        d=json.loads((RAW/f"danjuan_{CFG['dj_code'].lower()}_{metric}.json").read_text(encoding='utf-8'))['data']; f=pd.DataFrame(d[f'index_eva_{metric}_growths']); f['date']=pd.to_datetime(f.ts,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai').dt.tz_localize(None).dt.normalize().astype('datetime64[ns]'); return f[['date',metric]]
    val=leg('pe').merge(leg('pb'),on='date',validate='one_to_one'); val['pe']=pd.to_numeric(val.pe,errors='coerce'); val['pb']=pd.to_numeric(val.pb,errors='coerce')
    bonds=pd.DataFrame(json.loads((RAW/'eastmoney_cn_bond_yield.json').read_text(encoding='utf-8'))['rows']); bonds['date']=pd.to_datetime(bonds.date).astype('datetime64[ns]'); bonds['cn_10y']=pd.to_numeric(bonds.cn_10y,errors='coerce').where(lambda x:x>0); bonds=bonds.set_index('date').sort_index()[['cn_10y']].ffill()
    val=pd.merge_asof(val.sort_values('date'),px[['close']],left_on='date',right_index=True,direction='backward',allow_exact_matches=True); val=pd.merge_asof(val,bonds,left_on='date',right_index=True,direction='backward',allow_exact_matches=True); val=val.dropna(subset=['pe','pb','close','cn_10y']).reset_index(drop=True)
    if (val[['pe','pb']]<=0).any().any(): raise ValueError('non-positive valuation')
    val['eps_ttm']=val.close/val.pe; val['bps']=val.close/val.pb; val['graham_number']=np.sqrt(22.5*val.eps_ttm*val.bps); val['price_to_graham']=val.close/val.graham_number; val['graham_multiple']=np.sqrt(val.pe*val.pb/22.5); val['earnings_yield_pct']=100/val.pe; val['graham_index']=val.earnings_yield_pct/val.cn_10y; val['implied_roe_pct']=val.pb/val.pe*100
    for c in ['pe','pb','graham_multiple','graham_index']:
        a=val[c].to_numpy(float); val[c+'_pct']=[100*np.count_nonzero(a[:i+1]<=x)/(i+1) for i,x in enumerate(a)]
    val['history_count']=np.arange(1,len(val)+1); td=px.index.to_numpy(); idx=np.searchsorted(td,val.date.to_numpy(),side='right'); val['exec_idx']=idx; val['exec_date']=pd.NaT; ok=idx<len(px); val.loc[ok,'exec_date']=td[idx[ok]]; val['exec_close']=np.nan; val.loc[ok,'exec_close']=px.close.to_numpy()[idx[ok]]; return px,val

def main(top=20):
    OUT.mkdir(parents=True,exist_ok=True); px,val=load(); val.to_csv(OUT/'weekly_valuation_features.csv',index=False,encoding='utf-8-sig')
    bh,bht=gb.daily_curve(px,val,np.ones(len(val),dtype=np.int8)); bench=gb.metrics(bh,bht); bench['calendar_exposure']=float(bh.index[-1] is not None); bench['label']='Buy and hold (official H20596 total return)'; bh.to_frame().to_csv(OUT/'equity_buy_hold.csv',encoding='utf-8-sig')
    rules=mg.candidate_rules(val); print(f"{CFG['name']}: {len(val)} weeks {val.date.iloc[0].date()}..{val.date.iloc[-1].date()}, {len(rules)} candidates",flush=True)
    rows=[gb.evaluate_rule(px,val,r)|{'rule_idx':i} for i,r in enumerate(rules)]; grid=pd.DataFrame(rows).sort_values(['terminal_multiple','orders'],ascending=[False,True]).reset_index(drop=True); grid.to_csv(OUT/'grid_results.csv',index=False,encoding='utf-8-sig')
    bestfam=[]
    for fam,grp in grid.groupby('family',sort=False):
        z=grp.iloc[0].to_dict(); r=gb.Rule(fam,z['metric'],z['direction'],z['buy'],z['sell'],z['mode'],int(z['min_obs'])); bestfam.append(gb.evaluate_rule(px,val,r,detailed=True))
    top_rows=[]
    for _,z in grid.head(top).iterrows():
        r=gb.Rule(z['family'],z['metric'],z['direction'],z['buy'],z['sell'],z['mode'],int(z['min_obs'])); top_rows.append(gb.evaluate_rule(px,val,r,detailed=True))
    pd.DataFrame(bestfam).to_csv(OUT/'best_by_family.csv',index=False,encoding='utf-8-sig'); pd.DataFrame(top_rows).to_csv(OUT/'top_detailed.csv',index=False,encoding='utf-8-sig')
    # Metric-level leaders: maximum terminal wealth and maximum profitable round trips.
    labels={'pe':'PE-TTM','pb':'PB','graham_multiple':'R','graham_index':'GI'}; leaders={}
    for metric,label in labels.items():
        cand=grid[(grid.metric==metric)]
        z=cand.iloc[0].to_dict(); r=gb.Rule(z['family'],z['metric'],z['direction'],z['buy'],z['sell'],z['mode'],int(z['min_obs']))
        leaders[label]=gb.evaluate_rule(px,val,r,detailed=True)
    pd.DataFrame(leaders).T.to_csv(OUT/'best_by_indicator.csv',encoding='utf-8-sig')
    best=top_rows[0]; br=gb.Rule(best['family'],best['metric'],best['direction'],best['buy'],best['sell'],best['mode'],int(best['min_obs'])); curve,trades=gb.daily_curve(px,val,gb.targets_for(val,br)); curve.to_frame().to_csv(OUT/'equity_best.csv',encoding='utf-8-sig'); trades.to_csv(OUT/'trades_best.csv',index=False,encoding='utf-8-sig')
    # Save all paths for the top rule so later probability/robustness reports can audit it.
    latest=val.iloc[-1]; summary={'index':'coal','name':CFG['name'],'price_code':CFG['price_code'],'total_return_code':CFG['tri_code'],'generated_at':datetime.now(timezone.utc).isoformat(),'valuation_start':str(val.date.iloc[0].date()),'valuation_end':str(val.date.iloc[-1].date()),'weeks':len(val),'candidate_count':len(rules),'latest':{c:float(latest[c]) for c in ['pe','pb','graham_multiple','graham_index','implied_roe_pct','cn_10y']},'benchmark':bench,'best':best,'best_by_family':bestfam,'best_by_indicator':leaders}; (OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,default=lambda z:None),encoding='utf-8')
    show=['metric','family','mode','buy','sell','terminal_multiple','total_return','cagr','max_drawdown','round_trips','wins','win_rate','calendar_exposure']; print('BENCHMARK',bench['ending_value'],bench['cagr'],bench['max_drawdown']); print('BEST BY INDICATOR'); print(pd.DataFrame(leaders).T[show].to_string()); print('BEST OVERALL'); print(json.dumps(best,ensure_ascii=False,indent=2,default=lambda z:None))
if __name__=='__main__':
    argparse.ArgumentParser()
    main()
