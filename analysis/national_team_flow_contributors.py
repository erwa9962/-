"""Largest disclosed-share contributors behind selected quarterly signals."""
import json
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data/raw/authoritative/stats_history'; pos=pd.read_csv(ROOT/'data/national_team/direct_positions.csv',dtype={'security_code':str}); members={k:set(g.security_code) for k,g in pos.groupby('index_id')}
def frame(date):
    d=pd.DataFrame(json.loads((RAW/f'stats_{date}.json').read_text(encoding='utf-8'))); d['code']=d.SECURITY_CODE.astype(str).str.zfill(6); return d.set_index('code')
cache={}
selected={'csi300':['2017-12-31','2023-09-30','2026-03-31','2026-06-30'],'chinext':['2017-06-30','2020-12-31','2021-03-31','2021-06-30'],'consumer_leaders':['2025-12-31','2026-03-31','2026-06-30'],'healthcare':['2025-12-31','2026-03-31','2026-06-30'],'dividend_lowvol':['2016-12-31','2017-06-30','2026-03-31']}
for iid,dates in selected.items():
    print('\n###',iid)
    for dt in dates:
        t=pd.Timestamp(dt); prev=(t-pd.offsets.QuarterEnd(1)).date().isoformat()
        if prev not in cache: cache[prev]=frame(prev)
        if dt not in cache: cache[dt]=frame(dt)
        def sh(d,cal):
            cols=[f'TOTALSHARES_SUM_{j}' for j in ([0,1,2] if cal=='core' else [0,1,2,3,4])]; z=d.reindex(sorted(members[iid])); return pd.concat([pd.to_numeric(z.get(c),errors='coerce').fillna(0) for c in cols],axis=1).sum(axis=1)
        for cal in ['core','broad']:
            a,b=sh(cache[prev],cal),sh(cache[dt],cal); diff=b-a; names=cache[dt].get('SECURITY_NAME_ABBR');
            nz=diff[diff.abs()>0].sort_values(); print(dt,cal,'net',int(diff.sum()),'up',int((diff>0).sum()),'down',int((diff<0).sum()),'top+',[(names.get(k,k),int(v)) for k,v in diff.nlargest(3).items() if v>0],'top-',[(names.get(k,k),int(v)) for k,v in diff.nsmallest(3).items() if v<0])
