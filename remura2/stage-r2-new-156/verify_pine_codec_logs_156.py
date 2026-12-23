"""Validate exported no-alert Pine QA codec logs. Off-line only."""
import argparse,csv,json
from collections import defaultdict
from pathlib import Path
from footprint_codec_156 import ENCODING,MAX_ROWS,compact,decode,encode,legacy

def verify_csv(path):
    groups=defaultdict(list)
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if reader.fieldnames!=['Data','Messaggio']:raise ValueError('CSV header')
        for r in reader:
            s=r['Messaggio'];z=json.loads(s)
            if z.get('schema')!='remura.qa.fp.codec.v1':raise ValueError('log schema')
            k=tuple(z[k] for k in ('symbol','session','bar_close_ms','observed_ms','fp_ticks','fp_imbalance_pct'))
            groups[k].append((s,z))
    if not groups:raise ValueError('no observations')
    reports=[]
    for key,items in sorted(groups.items()):
        unique={s:z for s,z in items};messages=list(unique.items())
        unavailable=[z for _,z in messages if z['kind']=='unavailable']
        if unavailable:
            if len(messages)!=1:raise ValueError('unavailable mixed with rows')
            reports.append({'identity':key,'status':'unavailable'});continue
        code=[z for _,z in messages if z['kind']=='codec']
        if len(code)!=1:raise ValueError('missing/conflicting codec message')
        z=code[0];n=z['stream_sent'];old_n=z['legacy_sent'];total=z['total_rows'];budget=z['budget']
        if any(type(x) is not int for x in (n,old_n,total,budget,z['legacy_chars'],z['stream_chars'])) or not (100<=budget<=32000 and 0<=n<=min(total,MAX_ROWS) and 0<=old_n<=min(total,MAX_ROWS)):
            raise ValueError('counts/budget')
        if type(z['reference_enabled']) is not bool:raise ValueError('reference flag')
        if len(compact(z['codec']))!=z['stream_chars'] or z['stream_chars']>budget or z['legacy_chars']>budget:raise ValueError('length budget')
        decoded=decode(z['codec'],n)
        expected=ENCODING if n>old_n or (n>0 and n==old_n and z['stream_chars']<z['legacy_chars']) else 'legacy' if old_n else 'none'
        if z['selected']!=expected:raise ValueError('adaptive selection')
        references={}
        for s,record in messages:
            if record['kind']=='codec':continue
            if record['kind']!='reference' or not z['reference_enabled']:raise ValueError('unexpected log kind')
            first=record['first'];count=record['count']
            if type(first) is not int or type(count) is not int or not 0<=first<n or not 0<count<=n-first:raise ValueError('chunk coordinates')
            rr=json.loads(s,parse_int=str,parse_float=str)['rows']
            if not isinstance(rr,list) or len(rr)!=count:raise ValueError('chunk count')
            for i,r in enumerate(rr,first):
                if not isinstance(r,list) or len(r)!=8 or i in references:raise ValueError('row shape or overlapping chunk')
                references[i]=[('null' if v is None else v) for v in r[:6]]+r[6:]
        verified=False
        if z['reference_enabled']:
            if set(references)!=set(range(n)):raise ValueError('missing reference')
            inputs=[references[i] for i in range(n)]
            if inputs!=decoded:raise ValueError('lexical mismatch')
            modeled,count=encode(inputs,budget)
            if modeled!=z['codec'] or count!=n:raise ValueError('Pine/model encoding mismatch')
            if old_n<=n and len(legacy(inputs[:old_n]))!=z['legacy_chars']:raise ValueError('legacy count length mismatch')
            verified=True
        reports.append({'identity':key,'status':'ok' if verified else 'reference_disabled','total_rows':total,
            'stream_sent':n,'legacy_sent':old_n,'selected':expected,'lexical_verified':verified,
            'legacy_prefix_length_verified':verified and old_n<=n})
    return reports

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('csv',type=Path);a=p.parse_args()
    print(json.dumps(verify_csv(a.csv),indent=2))
