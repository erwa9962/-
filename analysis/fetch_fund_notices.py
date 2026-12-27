"""Retrieve official fund periodic-report text and PDF locators via public mirrors.

The reports are issued by fund managers; Eastmoney/CNINFO/SSE are used only to
locate and retrieve the unchanged report text.
"""
import json,time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.parse import urlencode

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data'/'raw'/'authoritative'/'fund_notices'; OUT.mkdir(parents=True,exist_ok=True)
UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36'
FUNDS=['510300','510310','510330','159919','159915','159977','159952','588080','588050','588000','512890','516130','159520','159938']

def get_json(url,referer):
    for n in range(4):
        try:
            with urlopen(Request(url,headers={'User-Agent':UA,'Referer':referer}),timeout=45) as r:return json.load(r)
        except Exception:
            if n==3:raise
            time.sleep(n+1)

for code in FUNDS:
    target=OUT/f'{code}_2025A.json'
    if target.exists(): print(code,'cached'); continue
    q=urlencode({'fundcode':code,'pageIndex':'1','pageSize':'100','type':'3'})
    listing=get_json('https://api.fund.eastmoney.com/f10/JJGG?'+q,f'https://fundf10.eastmoney.com/jjgg_{code}_3.html')
    matches=[x for x in listing.get('Data',[]) if '2025年年度报告' in x.get('TITLE','')]
    if not matches:
        print(code,'NO ANNUAL MATCH'); continue
    m=matches[0]; nid=m['ID']
    notice=get_json(f'https://np-cnotice-stock.eastmoney.com/api/content/ann?art_code={nid}&client_source=web&page_index=1','https://data.eastmoney.com/')
    data=notice.get('data') or {}
    if not data.get('notice_content'):
        print(code,'NO CONTENT'); continue
    obj={'fund_code':code,'title':m['TITLE'],'publish_date':m['PUBLISHDATEDesc'],'art_code':nid,'attach_url':data.get('attach_url'),'notice_content':data['notice_content']}
    target.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
    print(code,m['PUBLISHDATEDesc'],len(data['notice_content']),data.get('attach_url')); time.sleep(.25)
