"""Align disclosed-share changes with the valuation states used by the monitor."""
from __future__ import annotations
import json
import numpy as np
import pandas as pd
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FEATURES={
 'chinext':'reports/graham_chinext/weekly_valuation_features.csv',
 'csi300':'reports/multi_index_graham/csi300/weekly_valuation_features.csv',
 'star50':'reports/multi_index_graham/star50/weekly_valuation_features.csv',
 'dividend_lowvol':'reports/new_four_indices/lowvol/weekly_features.csv',
 'consumer_leaders':'reports/new_four_indices/consumption/weekly_features.csv',
 'healthcare':'reports/extended_indices_graham/healthcare/weekly_valuation_features.csv',
}
def zone(x,metric,direction,buy,sell):
    if pd.isna(x): return '无估值数据'
    if direction=='low_cheap': return '买入区' if x<=buy else '卖出区' if x>=sell else '中间区'
    return '买入区' if x>=buy else '卖出区' if x<=sell else '中间区'
def main():
    cfg=json.loads((ROOT/'config/monitor.json').read_text(encoding='utf-8'))['indices']; flows=pd.read_csv(ROOT/'data/national_team/flows.csv',dtype={'report_date':str})
    out=[]
    for index in cfg:
        iid=index['id']
        if iid not in FEATURES: continue
        v=pd.read_csv(ROOT/FEATURES[iid]); v['date']=pd.to_datetime(v.date); v=v.sort_values('date')
        g=flows[flows.index_id==iid].sort_values('report_date').copy(); g['dt']=pd.to_datetime(g.report_date)
        z=pd.merge_asof(g.sort_values('dt'),v,left_on='dt',right_on='date',direction='backward',allow_exact_matches=True,tolerance=pd.Timedelta(days=10))
        for cal in ['core','broad']:
            s=f'{cal}_shares'; z[f'{cal}_delta']=z[s].diff(); z[f'{cal}_delta_pct']=(z[s]/z[s].shift(1)-1)*100; z[f'{cal}_delta_yi']=z[f'{cal}_mv_yi'].diff()
            z[f'{cal}_signal']=np.select([z[s].shift(1).isna()|((z[s].shift(1)==0)&(z[s]==0)),((z[s].shift(1)==0)&(z[s]>0)),((z[s].shift(1)>0)&(z[s]==0)),z[f'{cal}_delta']>0,z[f'{cal}_delta']<0],['无基数','新检出','未检出','增持','减持'],default='不变')
        z['metric_value']=pd.to_numeric(z[index['metric']],errors='coerce'); z['zone']=[zone(x,index['metric'],index['direction'],float(index['buy']),float(index['sell'])) for x in z.metric_value]
        for _,r in z.iterrows():
            out.append({'index':index['name'],'index_id':iid,'report_date':r.report_date,'valuation_date':r.date.date().isoformat() if pd.notna(r.date) else '', 'metric':index['metric_label'],'value':r.metric_value,'zone':r.zone,'pe':r.pe,'pe_pct':r.pe_pct,'pb':r.pb,'pb_pct':r.pb_pct,'graham_index':r.graham_index,'graham_index_pct':r.graham_index_pct,'graham_multiple':r.graham_multiple,'graham_multiple_pct':r.graham_multiple_pct,'core_signal':r.core_signal,'core_delta_pct':r.core_delta_pct,'core_delta_yi':r.core_delta_yi,'broad_signal':r.broad_signal,'broad_delta_pct':r.broad_delta_pct,'broad_delta_yi':r.broad_delta_yi})
    o=pd.DataFrame(out); o.to_csv(ROOT/'reports/national_team/flow_signals.csv',index=False,encoding='utf-8-sig')
    pd.set_option('display.width',260); pd.set_option('display.max_columns',20); pd.set_option('display.max_rows',300)
    for iid,g in o.groupby('index_id',sort=False):
        print('\n########',g['index'].iloc[0],g.metric.iloc[0], '########')
        for cal in ['core','broad']:
            c=f'{cal}_signal'; d=f'{cal}_delta_pct'
            q=g[(g[c].isin(['增持','减持','新检出','未检出'])) & (g[d].abs()>=1)].copy()
            print('\n',cal,'material abs>=1%')
            cols=['report_date',c,d,f'{cal}_delta_yi','value','zone','pe','pe_pct','pb','pb_pct','graham_index','graham_index_pct','graham_multiple','graham_multiple_pct']
            print(q[cols].round(2).to_string(index=False))
            print('all disclosed directions in buy/sell zones:')
            for zz in ['买入区','卖出区','中间区']:
                x=g[(g.zone==zz)&g[c].isin(['增持','减持'])]; print(' ',zz,'增持',sum(x[c]=='增持'),'减持',sum(x[c]=='减持'),'增持中位幅度',round(x.loc[x[c]=='增持',d].median(),2) if sum(x[c]=='增持') else None,'减持中位幅度',round(x.loc[x[c]=='减持',d].median(),2) if sum(x[c]=='减持') else None)
if __name__=='__main__':main()
