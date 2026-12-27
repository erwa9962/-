"""Quarter-over-quarter changes in identifiable disclosed shares for six A-share indices."""
from __future__ import annotations
import json
from pathlib import Path
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data'/'raw'/'authoritative'/'stats_history'; OUT=ROOT/'data'/'national_team'/'flows.csv'
# Current official lists persisted from earlier research are reconstructed from positions CSV for latest;
# for historical matching use the same stock sets saved in direct_positions.csv.
pos=pd.read_csv(ROOT/'data'/'national_team'/'direct_positions.csv',dtype={'security_code':str})
members={k:set(g.security_code) for k,g in pos.groupby('index_id')}
rows=[]
for f in sorted(RAW.glob('stats_*.json')):
    d=pd.DataFrame(json.loads(f.read_text(encoding='utf-8'))); d['code']=d.SECURITY_CODE.astype(str).str.zfill(6); d=d.set_index('code'); date=str(d.REPORT_DATE.iloc[0])[:10]
    for iid,codes in members.items():
        s=d.reindex(sorted(codes)); shares=[pd.to_numeric(s.get(f'TOTALSHARES_SUM_{j}'),errors='coerce').fillna(0) for j in range(5)]; mv=[pd.to_numeric(s.get(f'MARKETCAP_SUM_{j}'),errors='coerce').fillna(0) for j in range(5)]
        core=sum(x.sum() for x in shares[:3]); broad=core+sum(x.sum() for x in shares[3:]); core_mv=sum(x.sum() for x in mv[:3]); broad_mv=core_mv+sum(x.sum() for x in mv[3:]);
        rows.append({'index_id':iid,'report_date':date,'core_shares':core,'broad_shares':broad,'core_mv_yi':core_mv/1e8,'broad_mv_yi':broad_mv/1e8,'core_stocks':int(sum((x>0).sum() for x in shares[:3])),'broad_stocks':int(sum((x>0).sum() for x in shares))})
x=pd.DataFrame(rows); x.to_csv(OUT,index=False,encoding='utf-8-sig')
pd.set_option('display.width',240); pd.set_option('display.max_columns',20)
for iid,g in x.groupby('index_id',sort=False):
    g=g.sort_values('report_date').copy()
    for cal in ['core','broad']:
        g[f'{cal}_dshares']=g[f'{cal}_shares'].diff(); g[f'{cal}_dpct']=g[f'{cal}_shares'].pct_change()*100; g[f'{cal}_dmv']=g[f'{cal}_mv_yi'].diff(); g[f'{cal}_mvpct']=g[f'{cal}_mv_yi'].pct_change()*100
    print('\n====',iid,'===='); print(g[['report_date','core_stocks','core_shares','core_dpct','core_dmv','broad_stocks','broad_shares','broad_dpct','broad_dmv']].round(2).to_string(index=False))
