"""Compare configured main-strategy crossings with disclosed national-team share changes."""
from __future__ import annotations
import json
from pathlib import Path
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
FEATURES={'chinext':'reports/graham_chinext/weekly_valuation_features.csv','csi300':'reports/multi_index_graham/csi300/weekly_valuation_features.csv','star50':'reports/multi_index_graham/star50/weekly_valuation_features.csv','dividend_lowvol':'reports/new_four_indices/lowvol/weekly_features.csv','consumer_leaders':'reports/new_four_indices/consumption/weekly_features.csv','healthcare':'reports/extended_indices_graham/healthcare/weekly_valuation_features.csv'}
cfg=json.loads((ROOT/'config/monitor.json').read_text(encoding='utf-8'))['indices']; flows=pd.read_csv(ROOT/'data/national_team/flows.csv',dtype={'report_date':str}); events=[]
for idx in cfg:
    iid=idx['id']
    if iid not in FEATURES: continue
    v=pd.read_csv(ROOT/FEATURES[iid]); v['date']=pd.to_datetime(v.date); v=v.sort_values('date').reset_index(drop=True); m=idx['metric']; buy,sell=float(idx['buy']),float(idx['sell']); high=idx['direction']=='high_cheap'; state=0; prev=None
    for _,r in v.iterrows():
        x=float(r[m]); enter=(x>=buy) if high else (x<=buy); leave=(x<=sell) if high else (x>=sell)
        ev=None
        if state==0 and enter: state=1; ev='买入'
        elif state==1 and leave: state=0; ev='卖出'
        if ev:
            events.append({'index':idx['name'],'id':iid,'date':r.date.date().isoformat(),'event':ev,'metric':m,'value':x,'buy_line':buy,'sell_line':sell,'initial':prev is None}); prev=r.date
    print(idx['name'],'signals:',[(e['date'],e['event'],round(e['value'],4)) for e in events if e['id']==iid])

pd.set_option('display.width',260); pd.set_option('display.max_columns',30)
rows=[]
for e in events:
    dt=pd.Timestamp(e['date']); qend=dt+pd.offsets.QuarterEnd(0); qstart=qend-pd.offsets.QuarterBegin(startingMonth=qend.month)+pd.Timedelta(days=1)
    g=flows[flows.index_id==e['id']].sort_values('report_date').copy(); g['dt']=pd.to_datetime(g.report_date); prior=g[g.dt<qstart]; current=g[(g.dt>=qstart)&(g.dt<=qend)]; nxt=g[g.dt>qend].head(1)
    out=dict(e); out['quarter']=qend.date().isoformat()
    for label,sel in [('前季',prior.tail(1)),('本季',current),('下季',nxt)]:
        if sel.empty:
            for cal in ['core','broad']:
                for sfx in ['signal','delta_pct']:
                    out[f'{label}_{cal}_{sfx}']=None
        else:
            rr=sel.iloc[0]; q=rr.report_date; prevdate=(pd.Timestamp(q)-pd.offsets.QuarterEnd(1)).date().isoformat(); base=g[g.report_date==prevdate].iloc[0]
            for cal in ['core','broad']:
                ds=rr[f'{cal}_shares']-base[f'{cal}_shares']; pct=(rr[f'{cal}_shares']/base[f'{cal}_shares']-1)*100 if base[f'{cal}_shares'] else float('nan'); sig='增持' if ds>0 else '减持' if ds<0 else '不变'; out[f'{label}_{cal}_signal']=sig; out[f'{label}_{cal}_delta_pct']=pct
    rows.append(out)
o=pd.DataFrame(rows); o.to_csv(ROOT/'reports/national_team/model_vs_national_events.csv',index=False,encoding='utf-8-sig')
cols=['index','date','event','value','quarter']+[f'{label}_{cal}_signal' for label in ['前季','本季','下季'] for cal in ['core','broad']]+[f'{label}_{cal}_delta_pct' for label in ['前季','本季','下季'] for cal in ['core','broad']]
print('\nDETAIL\n',o[cols].round(2).to_string(index=False))
print('\nCOUNTS')
for (name,event),g in o.groupby(['index','event'],sort=False):
    print(name,event,'n',len(g))
    for cal in ['core','broad']:
        print(' ',cal,'前季',g[f'前季_{cal}_signal'].value_counts().to_dict(),'本季',g[f'本季_{cal}_signal'].value_counts().to_dict(),'下季',g[f'下季_{cal}_signal'].value_counts().to_dict())
