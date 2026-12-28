"""Chronological holdout and threshold-neighbour diagnostics for CSI Coal."""
import json
import numpy as np
import pandas as pd
import graham_backtest as gb
import multi_index_graham as mg
import coal_index_graham as coal
from other_indices_robustness import window_result

OUT=coal.OUT; TRAIN_START='2016-12-28'; TRAIN_END='2022-12-30'; TEST_START='2023-01-03'; TEST_END='2026-12-28'

def main():
    px,val=coal.load(); train_val=val.loc[val.date<=pd.Timestamp(TRAIN_END)].copy().reset_index(drop=True); rules=mg.candidate_rules(train_val); ed=val.exec_date.reset_index(drop=True); ep=val.exec_close.to_numpy(float); rows=[]
    for i,r in enumerate(rules):
        targets=gb.targets_for(val,r); tr,tro=window_result(ed,targets,ep,px,TRAIN_START,TRAIN_END); te,teo=window_result(ed,targets,ep,px,TEST_START,TEST_END); rows.append({'rule_idx':i,'family':r.family,'metric':r.metric,'direction':r.direction,'mode':r.mode,'buy':r.buy,'sell':r.sell,'train_multiple':tr,'train_orders':tro,'test_multiple':te,'test_orders':teo})
    split=pd.DataFrame(rows); split.to_csv(OUT/'train_test_results.csv',index=False,encoding='utf-8-sig'); bench_tr=float(px.loc[TRAIN_START:TRAIN_END,'close'].iloc[-1]/px.loc[TRAIN_START:TRAIN_END,'close'].iloc[0])*(1-gb.COST_ONE_WAY)**2; bench_te=float(px.loc[TEST_START:TEST_END,'close'].iloc[-1]/px.loc[TEST_START:TEST_END,'close'].iloc[0])*(1-gb.COST_ONE_WAY)**2
    ordered=split.sort_values(['train_multiple','train_orders','rule_idx'],ascending=[False,True,True]); best_tr=ordered.iloc[0].to_dict(); fam_best=ordered.groupby('family',sort=False).head(1)
    summary={'train':[TRAIN_START,TRAIN_END],'test':[TEST_START,TEST_END],'train_weeks':len(train_val),'candidate_count':len(rules),'benchmark_train':bench_tr,'benchmark_test':bench_te,'train_selected':best_tr,'family_best':fam_best.to_dict('records')}; (OUT/'robustness_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,default=lambda x:None),encoding='utf-8')
    print(f'train weeks={len(train_val)} candidates={len(rules)} bench train {bench_tr:.4f}x test {bench_te:.4f}x'); print('TRAIN SELECTED',best_tr); print(fam_best[['family','metric','mode','buy','sell','train_multiple','train_orders','test_multiple','test_orders']].to_string(index=False))

if __name__=='__main__': main()
