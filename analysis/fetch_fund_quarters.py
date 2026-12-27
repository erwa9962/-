"""Locate latest quarterly reports to check >=20% single-investor disclosures."""
import json,time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.parse import urlencode
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'data'/'raw'/'authoritative'/'fund_quarters'; OUT.mkdir(parents=True,exist_ok=True)
UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36'
FUNDS=['510300','510310','510330','159919','159915','159977','159952','588080','588050']
def get(url,ref):
    with urlopen(Request(url,headers={'User-Agent':UA,'Referer':ref}),timeout=45) as r:return json.load(r)
for code in FUNDS:
    for report,marker in [('Q3','2026年第3季度报告'),('Q2','2026年第2季度报告')]:
        target=OUT/f'{code}_2026{report}.json'
        if target.exists(): continue
        q=urlencode({'fundcode':code,'pageIndex':'1','pageSize':'30','type':'3'})
        listing=get('https://api.fund.eastmoney.com/f10/JJGG?'+q,f'https://fundf10.eastmoney.com/jjgg_{code}_3.html')
        ms=[x for x in listing.get('Data',[]) if marker in x.get('TITLE','').replace(' ','')]
        if not ms: print(code,report,'NO MATCH',flush=True); continue
        m=ms[0]; a=get(f"https://np-cnotice-stock.eastmoney.com/api/content/ann?art_code={m['ID']}&client_source=web&page_index=1",'https://data.eastmoney.com/')['data']
        target.write_text(json.dumps({'code':code,'title':m['TITLE'],'date':m['PUBLISHDATEDesc'],'art_code':m['ID'],'attach_url':a.get('attach_url')},ensure_ascii=False,indent=2),encoding='utf-8')
        print(code,report,m['ID'],a.get('attach_url'),flush=True); time.sleep(.2)
