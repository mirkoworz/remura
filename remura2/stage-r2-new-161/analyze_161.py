"""Summarize verified native Pine CSV evidence; does not write to live archives."""
import csv,json,sys
from decimal import Decimal
from pathlib import Path
from verify_pine_161 import verify_csv
from hashlib import sha256
from collections import Counter

def analyze(p):
    rows=verify_csv(p); meta={}; wire={}
    with p.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f);col=next(k for k in ('Messaggio','Message') if k in reader.fieldnames)
        for rec in reader:
            s=rec[col]
            if s.startswith('R160|META|'):
                m=json.loads(s.split('|',2)[2]);meta[m['event_id']]=m
            if s.startswith('R160|WIRE|'):
                w=json.loads(s.split('|',2)[2],parse_float=Decimal);wire[w.get('snapshot',{}).get('event_id',w.get('event_id'))]=w
    candles=[]
    for row in rows:
        event=row['event'];m=meta[event];w=wire[event];ss=w.get('snapshot');detail={}
        if ss:
            bars=w['m1']['rows'];o=ss['ohlc'];q=w['delta_qa'];close=ss['bar_close_ms'];opened=ss['bar_open_ms']
            consecutive=(len(bars)==5 and close-opened==300000 and all(z[0]==opened+i*60000 and z[1]==opened+(i+1)*60000 for i,z in enumerate(bars)))
            detail={'close_ms':close,'rome_close':w['clock']['rome_close'],'m1_count':len(bars),'m1_consecutive':consecutive,'science_eligible':q['science_eligible'],'reason':q['reason'],'footprint_rows_consistent':q['footprint_rows_consistent'],'footprint_totals_consistent':q['footprint_totals_consistent'],'m1_minus_m5_volume':q['m1_minus_m5_volume'],'sent_delay_ms':ss['sent_clock_ms']-close}
            if consecutive and all(z[i] is not None for z in bars for i in range(2,7)) and all(o[k] is not None for k in ('open','high','low','close')):
                agg=(bars[0][2],max(z[3] for z in bars),min(z[4] for z in bars),bars[-1][5])
                detail['m1_minus_m5_ohlc']=[str(a-o[k]) for a,k in zip(agg,('open','high','low','close'))]
                detail['m1_volume']=str(sum(z[6] for z in bars))
        candles.append({**row,**detail,'wire_chars':m['wire_chars'],'stream_chars':m['stream_chars']})
    return {'csv_sha256':sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size,'count':len(candles),'total_rows':sum(r['total'] for r in candles),'legacy_sent':sum(r['legacy'] for r in candles),'sent_rows':sum(r['sent'] for r in candles),'science_eligible_count':sum(r.get('science_eligible') is True for r in candles),'candles':candles}

if __name__=='__main__':
    print(json.dumps(analyze(Path(sys.argv[1])),indent=2,default=str))
