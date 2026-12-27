"""Compact summary of flow directions conditional on valuation cheapness."""
import numpy as np
import pandas as pd
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
d=pd.read_csv(ROOT/'reports/national_team/flow_signals.csv')
metric_pct={'PB':'pb_pct','PE-TTM':'pe_pct','格雷厄姆指数GI':'graham_index_pct','R=点位/格雷厄姆数':'graham_multiple_pct'}
def cheap(r):
    pct=r[metric_pct[r.metric]]
    if pd.isna(pct): return np.nan
    # All outputs are 0..100 where higher means cheaper.
    return pct if r.metric=='格雷厄姆指数GI' else 100-pct
d['cheap_pct']=[cheap(r) for _,r in d.iterrows()]
d.to_csv(ROOT/'reports/national_team/flow_signals.csv',index=False,encoding='utf-8-sig')
for iid,g in d.groupby('index_id',sort=False):
    print('\n'+g['index'].iloc[0]+' | 便宜度百分位越高=按本模型越便宜')
    for cal in ['core','broad']:
        for mode in ['all','abs>=1%']:
            mask=pd.Series(True,index=g.index) if mode=='all' else g[f'{cal}_delta_pct'].abs()>=1
            s=g[mask & g.cheap_pct.notna()]; parts=[]
            for sig in ['增持','减持']:
                x=s[s[f'{cal}_signal']==sig]
                parts.append(f'{sig} n={len(x)} 中位便宜度={x.cheap_pct.median():.1f} 买入区={sum(x.zone=="买入区")} 卖出区={sum(x.zone=="卖出区")}')
            print(f'  {cal:5} {mode:7} | '+' | '.join(parts))
