"""R2-NEW.136: isolated receiver test, never sends network requests or writes live archive."""
import sys, importlib.util, copy, json, tempfile, sqlite3, hashlib, dataclasses, re
from pathlib import Path
from itertools import product
from contextlib import closing
ROOT=Path('/srv/remura2')
STAGE=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from collectors import tradingview_science_v3 as legacy
spec=importlib.util.spec_from_file_location('collectors.tradingview_science_v3',STAGE/'collectors/tradingview_science_v3.py')
v=importlib.util.module_from_spec(spec);sys.modules[spec.name]=v;spec.loader.exec_module(v)
import collectors
collectors.tradingview_science_v3=v
from collectors import tradingview_science_v3_production_pull as b
from collectors.tv_watchlist_131 import WATCHLIST,PRODUCTION_COHORT,WATCHLIST_IDENTITIES
from engine import tv_science_v3_lifecycle_130 as l
from engine import tv_science_v3_storage_view as sv
from engine import tv_science_v3_live_compact as a
from engine import tv_science_v3_partitions as p
from test_tradingview_science_v3 import fixture,raw,T
from test_tradingview_science_v3_production_pull import packet,Transport
MODE='PRODUCTION_INTERCLASS'
versions=list(v.PINE_MODELS)
def sample(symbol,version,typ=None,wrapper=None):
    typ=typ or PRODUCTION_COHORT[symbol][0]
    x=fixture(symbol,typ,symbol.split(':')[1][:-2] if typ=='futures' else None)
    x['snapshot']['version']=version
    x['snapshot']['event_id']=x['snapshot']['event_id'].rsplit('|',1)[0]+'|'+version
    x['configuration']['indicator_version']=version
    x['cvd']['model']=v.PINE_MODELS[version]
    if wrapper:
        x['snapshot']['symbol']=x['configuration']['symbol']=wrapper
        x['snapshot']['event_id']=wrapper+'|'+x['snapshot']['event_id'].split('|',1)[1]
    return x
def diagnostic(x):
    s=x['snapshot'];return dict(schema=v.ERROR,reason='CORE_SIZE_LIMIT',symbol=s['symbol'],event_id=s['event_id'],bar_close_ms=s['bar_close_ms'])
def rejects(x):
    try:b.cohort_packet(raw(x),MODE)
    except (v.Reject,ValueError):return
    raise AssertionError('unexpected acceptance')
valid=0
for version in versions:
    for s,types in PRODUCTION_COHORT.items():
        for typ in types:
            assert b.cohort_packet(raw(sample(s,version,typ)),MODE).symbol==s;valid+=1
    for alias,s in WATCHLIST_IDENTITIES.items():
        assert b.cohort_packet(raw(sample(s,version,wrapper=alias)),MODE).symbol==s;valid+=1
    for s in WATCHLIST:
        assert b.cohort_packet(raw(diagnostic(sample(s,version))),MODE).symbol==s
negative=0
for sversion,eversion,cversion,mversion in product(versions,repeat=4):
    x=sample('FX:EURUSD',sversion)
    x['snapshot']['event_id']=x['snapshot']['event_id'].rsplit('|',1)[0]+'|'+eversion
    x['configuration']['indicator_version']=cversion
    x['cvd']['model']=v.PINE_MODELS[mversion]
    if len({sversion,eversion,cversion,mversion})==1:
        b.cohort_packet(raw(x),MODE)
    else:rejects(x);negative+=1
for version in versions:
    for section,key,value in [('snapshot','version','1.0.0-rc3.5'),('snapshot','event_id','wrong'),('configuration','indicator_version','1.0.0-rc3.5'),('cvd','model','wrong'),('clock','chart_session','extended'),('snapshot','profile','profile-2'),('configuration','profile','profile-3'),('chart','ticker_standard','OANDA:EURUSD'),('snapshot','confirmed',False)]:
        x=sample('FX:EURUSD',version);x[section][key]=value;rejects(x);negative+=1
    x=sample('FX:EURUSD',version);del x['cvd']['model'];rejects(x);negative+=1
    x=diagnostic(sample('FX:EURUSD',version));x['event_id']=x['event_id'].rsplit('|',1)[0]+'|1.0.0-rc3.5';rejects(x);negative+=1
# One mixed historical batch; do not infer scientific equivalence from synthetic equality.
samples=[sample(s,version) for s in WATCHLIST for version in versions]
for i in range(0,len(samples),2):
    x,y=[b.cohort_packet(raw(k),MODE) for k in samples[i:i+2]]
    assert x.event!=y.event and x.config_sha!=y.config_sha and x.symbol==y.symbol and x.close_ms==y.close_ms
    assert dataclasses.asdict(legacy.validate(raw(samples[i])))==dataclasses.asdict(x)
with tempfile.TemporaryDirectory(prefix='remura-dual136-') as tmp:
    temp=Path(tmp);db=temp/'tv-v3-production-real.sqlite'
    v.Archive(db,synthetic=False,floor=0)
    l.cutover(db,floor=0)
    packets=[packet(x) for x in samples];expected={q['sha']:q['body'].encode() for q in packets}
    class Queue(Transport):
        def pull(self):return {'mode':MODE,'packets':self.packets[:b.BATCH]}
        def ack(self,digests):
            self.packets=[q for q in self.packets if q['sha'] not in digests]
            return super().ack(digests)
    q=Queue(packets+[packets[0]],mode=MODE); ack=[]
    while q.packets:
        r=l.run_cycle(db,q,b.drain,floor=0);assert r['received']==r['acknowledged'];ack.append(r['received'])
    out=temp/'restored.sqlite';r=l.export_native(db,out,floor=0);assert r['rows']==len(expected)
    with closing(sqlite3.connect(out)) as c:
        rows=c.execute('SELECT sha256,compressed,raw_bytes,identity_conflict FROM packets').fetchall()
        assert {sha:v.restore(blob,size,sha) for sha,blob,size,_ in rows}==expected
        assert not any(row[-1] for row in rows)
# Bounded read-only real RC3.3 archive compatibility, max 60 distinct exact feeds.
real=0
with sv.view(ROOT/'private/tv-v3-production-real.sqlite') as (c,obj):
    assert obj is not None
    symbols=[r[0] for r in c.execute('SELECT DISTINCT symbol FROM packets LIMIT 60')]
    for symbol in symbols:
        row=c.execute(a.FULL+' WHERE symbol=? AND schema_name=? ORDER BY close_ms DESC,sha256 LIMIT 1',(symbol,v.SCHEMA)).fetchone()
        if row is None:continue
        body=obj.raw(c,row)
        prev=legacy.validate(body);nxt=b.cohort_packet(body,MODE)
        assert dataclasses.asdict(prev)==dataclasses.asdict(nxt)
        assert hashlib.sha256(body).hexdigest()==row[0]
        real+=1
report=dict(accepted_full_feed_type_wrapper=valid,accepted_diagnostics=2*len(WATCHLIST),negative_rejected=negative,mixed_archive_packets=len(expected),ack_batches=ack,raw_restore_exact=True,identity_conflicts=0,real_rc33_distinct_feeds=real)
print(json.dumps(report,sort_keys=True))
