"""R2-NEW.154: pair independent M1 QA CSV with immutable production raw.
Offline/read-only archive; no signals and no provider-refetch assertion.
"""
import argparse, csv, hashlib, json, sqlite3, sys, time, zlib
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from decimal import Decimal as D

BASE=Path('/srv/remura2')
sys.path.insert(0,str(BASE/'stage-r2-new-151'))
from reconcile_151 import assess, compare, loads, number

def sha(raw): return hashlib.sha256(raw).hexdigest()

def market_equal(a,b,tick):
    assert len(a)==len(b)==5
    diffs=[number(x)-number(y) for x,y in zip(a,b)]
    return dict(ohlc=all(abs(x)<=tick/2 for x in diffs[:4]),
                volume=abs(diffs[4])<=max(D('0.000001'),max(abs(number(a[4])),abs(number(b[4])))*D('0.000001')),
                diff=[str(x) for x in diffs])

def read_logs(path):
    groups=defaultdict(list)
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if reader.fieldnames!=['Data','Messaggio']: raise ValueError('CSV schema')
        for row in reader:
            raw=row['Messaggio'].encode('utf-8'); x=loads(raw)
            if x['schema']!='remura.qa.m1.reconcile.v1' or x['symbol']!='FX:EURUSD' or x['session']!='regular': raise ValueError('log identity')
            if x['contiguous'] is not True: raise ValueError('log cadence')
            if x['capture_close_ms']!=x['bar_close_ms']+60000 or x['observed_ms']<x['capture_close_ms']: raise ValueError('log time')
            # CSV timestamp is display-log time, observation timestamp remains separate.
            dt=datetime.fromisoformat(row['Data'])
            if dt.tzinfo is None or abs(round(dt.timestamp()*1000)-x['observed_ms'])>1000: raise ValueError('CSV timestamp')
            key=x['bar_close_ms']
            groups[key].append((raw,x))
    if not groups: raise ValueError('empty CSV')
    selected={}
    for key, items in groups.items():
        a={k:v for k,v in items[0][1].items() if k!='observed_ms'}
        if any({k:v for k,v in x.items() if k!='observed_ms'}!=a for _,x in items): raise ValueError('conflicting log duplicates')
        selected[key]=min(items,key=lambda q:q[1]['observed_ms'])
    return groups, selected

def analyze(path, archive, ingested_ms):
    groups, selected=read_logs(path)
    keys=sorted(selected)
    expected=list(range(keys[0],keys[-1]+1,300000))
    if keys!=expected: raise ValueError('missing M5 observations')
    db=sqlite3.connect(archive.resolve().as_uri()+'?mode=ro',uri=True)
    db.execute('PRAGMA query_only=ON')
    rows=db.execute('SELECT sha256,close_ms,received_us,identity_conflict,compressed FROM packets WHERE symbol=? AND close_ms BETWEEN ? AND ? ORDER BY close_ms',('FX:EURUSD',keys[0],keys[-1])).fetchall()
    db.close()
    by=defaultdict(list)
    for row in rows: by[row[1]].append(row)
    if set(by)!=set(keys) or any(len(v)!=1 for v in by.values()): raise ValueError('original archive coverage or duplicates')
    out=[]
    for end in keys:
        digest,close,received_us,conflict,compressed=by[end][0]
        if conflict or compressed is None: raise ValueError('conflict or cold original')
        raw=zlib.decompress(compressed)
        if sha(raw)!=digest: raise ValueError('original SHA')
        late_raw,x=selected[end]
        z=loads(raw);s=z['snapshot']
        if s['version']!='1.0.0-rc3.3' or s['timeframe']!='5' or s['realtime'] is not True: raise ValueError('wrong production variant')
        if not end<=s['sent_clock_ms']<x['observed_ms']: raise ValueError('observation order')
        pair=compare(raw,digest,late_raw,ingested_ms)
        old5=[s['ohlc'][k] for k in ('open','high','low','close')]+[z['chart']['volume']]
        old1=z['m1']['rows']
        tick=number(x['mintick'])
        pair['same_m5']=market_equal(old5,x['m5'],tick)
        pair['original_m1_vs_later_m5']=assess(old1,x['m5'],x['bar_open_ms'],end,tick)
        pair['later_m1_vs_original_m5']=assess(x['m1'],old5,x['bar_open_ms'],end,tick)
        changed=[]
        for a,b in zip(old1,x['m1']):
            if a[:2]!=b[:2]: raise ValueError('M1 identity')
            q=market_equal(a[2:],b[2:],tick)
            if not(q['ohlc'] and q['volume']): changed.append({'open_ms':a[0],**q})
        pair.update(original_sent_ms=s['sent_clock_ms'],original_received_us=received_us,
                    original_after_later_observation=received_us//1000>x['observed_ms'],
                    m1_changed=changed,duplicate_log_count=len(groups[end]),
                    all_later_sha=[sha(q[0]) for q in groups[end]])
        out.append(pair)
    def counts(field):
        return {k:sum(r[field][k] for r in out) for k in ('m1_m5_ohlc_match','m1_m5_volume_match')}|{'both':sum(r[field]['m1_m5_ohlc_match'] and r[field]['m1_m5_volume_match'] for r in out)}
    def both(a): return a['m1_m5_ohlc_match'] and a['m1_m5_volume_match']
    orig_bad=[r for r in out if not both(r['original'])]
    summary=dict(raw_log_rows=sum(map(len,groups.values())),unique_m5=len(keys),unique_m1=len(keys)*5,
        identical_market_duplicate_rows=sum(map(len,groups.values()))-len(keys),missing=0,
        original=counts('original'),later=counts('later'),original_m1_vs_later_m5=counts('original_m1_vs_later_m5'),
        later_m1_vs_original_m5=counts('later_m1_vs_original_m5'),
        same_m5_ohlc=sum(r['same_m5']['ohlc'] for r in out),same_m5_volume=sum(r['same_m5']['volume'] for r in out),
        same_m5_both=sum(r['same_m5']['ohlc'] and r['same_m5']['volume'] for r in out),
        original_bad_later_good=sum(not both(r['original']) and both(r['later']) for r in out),
        original_good_later_bad=sum(both(r['original']) and not both(r['later']) for r in out),
        original_bad_same_m5=sum(r['same_m5']['ohlc'] and r['same_m5']['volume'] for r in orig_bad),
        m1_changed_bars=sum(len(r['m1_changed']) for r in out),m5_with_m1_change=sum(bool(r['m1_changed']) for r in out),
        m1_changed_ohlc=sum(not q['ohlc'] for r in out for q in r['m1_changed']),
        m1_changed_volume=sum(not q['volume'] for r in out for q in r['m1_changed']),
        m5_first_close_ms=keys[0],m5_last_close_ms=keys[-1],
        min_observation_delay_ms=min(r['observed_ms']-r['close_ms'] for r in out),
        max_observation_delay_ms=max(r['observed_ms']-r['close_ms'] for r in out),
        original_archived_after_later=sum(r['original_after_later_observation'] for r in out))
    return {'version':'R2-NEW.154','source_csv_sha256':sha(path.read_bytes()),'available_to_remura_ms':ingested_ms,
            'provider_refetch_certified':False,'original_immutable':True,'symbol':'FX:EURUSD','session':'regular','summary':summary,'pairs':out}

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--csv',type=Path,required=True)
    p.add_argument('--archive',type=Path,required=True)
    p.add_argument('--available-ms',type=int,required=True)
    a=p.parse_args()
    print(json.dumps(analyze(a.csv,a.archive,a.available_ms),indent=2))
