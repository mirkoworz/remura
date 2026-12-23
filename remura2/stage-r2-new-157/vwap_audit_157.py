"""Offline real production and isolated RC3.4 VWAP audit.
Reuse immutable cold-pack format, verify raw identity and SHA; no live writes.
HLC3 weighted moments from archive only; not an independent feed validation.
"""
import collections as C, hashlib, json, math, os, sqlite3, sys, time,zlib
from pathlib import Path
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo
from calendar_policy_157 import classify,transition,finite,integer
ROOT=Path('/srv/remura2')
sys.path.insert(0,str(ROOT))
from engine import tv_science_v3_compact_pack as pack

def sha(b):return hashlib.sha256(b).hexdigest()
def scan(db, coldroot, add, canary=False):
    cold=C.defaultdict(dict);seen=set();total=hot=0
    def read(raw,m):
        nonlocal total
        digest,sym,cl,recv,conflict,nbytes,config=m
        if len(raw)!=nbytes or sha(raw)!=digest or digest in seen:raise ValueError('integrity')
        seen.add(digest);total+=len(raw)
        x=json.loads(raw)
        if pack.v.archive_symbol(x['snapshot']['symbol'])!=sym or x['snapshot']['bar_close_ms']!=cl:raise ValueError('identity')
        add(x,m)
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
        c.execute('PRAGMA query_only=ON');c.execute('BEGIN')
        assert c.execute('SELECT synthetic FROM metadata WHERE id=1').fetchone()==(0,)
        cat=c.execute('SELECT count(*),sum(identity_conflict),min(close_ms),max(close_ms),max(received_us),sum(raw_bytes) FROM packets').fetchone()
        s='SELECT sha256,symbol,close_ms,received_us,identity_conflict,raw_bytes,config_sha256'
        if not canary:
            for *m,name in c.execute(s+',cold_partition FROM packets WHERE compressed IS NULL'):cold[name][m[0]]=m
        for *m,compressed in c.execute(s+',compressed FROM packets WHERE compressed IS NOT NULL'):
            read(zlib.decompress(compressed),m);hot+=1
        c.rollback()
    for name,want in sorted(cold.items()):
        folder=coldroot/name
        if len(name)!=75 or not folder.is_dir():raise ValueError('pack path')
        if json.loads((folder/'manifest.json').read_text())['rows']!=len(want):raise ValueError('pack count')
        with closing(sqlite3.connect((folder/'index.sqlite').as_uri()+'?mode=ro',uri=True)) as idx,(folder/'blocks.bin').open('rb') as stream:
            idx.execute('PRAGMA query_only=ON')
            if idx.execute('SELECT count(*) FROM packets').fetchone()[0]!=len(want):raise ValueError('index count')
            for bid,*fields in idx.execute('SELECT id,offset,packed,plain,sha,records FROM blocks ORDER BY id'):
                block=pack.unpack(stream,fields)
                positions={row[0].hex():row[1] for row in idx.execute('SELECT digest,pos FROM packets WHERE block=?',(bid,))}
                pos=0
                for _ in range(fields[-1]):
                    recv,flag,n=pack.HEADER.unpack_from(block,pos);end=pos+pack.HEADER.size+n
                    if not 0<n<=pack.v.MAX_BODY or end>len(block):raise ValueError('bounds')
                    raw=block[pos+pack.HEADER.size:end];digest=sha(raw);m=want.pop(digest)
                    if positions.pop(digest)!=pos or recv!=m[3] or flag!=m[4]:raise ValueError('catalog')
                    read(raw,m);pos=end
                if pos!=len(block) or positions:raise ValueError('coverage')
        if want:raise ValueError('missing raw')
        time.sleep(.002)
    if len(seen)!=cat[0] or total!=cat[5]:raise ValueError('totals')
    return dict(rows=cat[0],conflicts=cat[1],first_close_ms=cat[2],last_close_ms=cat[3],receipt_cut_us=cat[4],raw_bytes=total,hot=hot,cold=cat[0]-hot,packs=len(cold))

def local_time(ms,tz):
    return datetime.fromtimestamp(ms/1000,ZoneInfo(tz)).strftime('%a %H:%M %z')
def recompute(rows, counter, gaps):
    """Exact source epoch starts at first observed chart bar, all source counts present.
    Weighted Welford variance for stable calculation, not Pine bit-level equivalence."""
    prev=None; complete=False;weight=mean=m2=0.0
    for r in sorted(rows,key=lambda x:(x['close'],x['sha'])):
        if prev is None:
            complete=r['open']==r['first'] and r['n']==1 and r['g']==0 and r['reset']
        else:
            t=transition(prev,r);counter['transition:'+t]+=1
            if t=='SOURCE_GAP_OBSERVED':
                label=local_time(prev['close'],r['tz'])+' -> '+local_time(r['open'],r['tz'])
                gaps[label]+=1
            if t not in ('ADJACENT','SOURCE_GAP_OBSERVED') or r['reset']:complete=False
        prev=r
        if not r['valid'] or r['conflict'] or not finite(r['price']) or not finite(r['vol']) or r['vol']<0:
            complete=False
        if not complete:
            counter['recompute:UNAVAILABLE_FULL_EPOCH']+=1;continue
        w=r['vol'];price=r['price']
        if w:
            new_weight=weight+w; delta=price-mean
            mean+=delta*w/new_weight;m2+=w*delta*(price-mean);weight=new_weight
        if weight<=0:
            counter['recompute:UNAVAILABLE_FULL_EPOCH']+=1;continue
        sigma=math.sqrt(max(0,m2/weight))
        vt=max(1e-9,abs(r['vwap'])*1e-10)
        st=max(1e-8,abs(mean)*1e-9)
        matches=(math.isclose(weight,r['sum'],rel_tol=1e-10,abs_tol=1e-6) and abs(mean-r['vwap'])<=vt and abs(sigma-r['sigma'])<=st)
        counter['recompute:MATCH' if matches else 'recompute:MISMATCH']+=1

def run():
    t0=time.monotonic();stats=C.defaultdict(C.Counter);epochs=C.defaultdict(list);offsets=C.defaultdict(C.Counter);opens=C.defaultdict(C.Counter);gaps=C.defaultdict(C.Counter)
    def add(source,x,m):
        digest,sym,cl,recv,conflict,_,config=m;s=x['snapshot'];clock=x['clock'];chart=x['chart'];cfg=x['vwap_configuration'];op=s['bar_open_ms']
        label='|'.join((source,s['version'],chart['ticker_standard'],clock['chart_session'],cfg['effective_anchor_mode']))
        identity=(label,s['profile'],config,clock['exchange_timezone'])
        for period in ('day','week'):
            v=x['vwap_'+period]; anchor=clock[('ny_' if cfg['effective_anchor_mode']=='NY17 FX' else 'feed_')+period+'_anchor_ms']
            q=classify(v,op,cl,anchor);key=(label,period);c=stats[key];c['packets']+=1;c['reason:'+q['reason']]+=1
            for field in ('value','valid','strict'):c[field]+=int(q[field])
            if q['offset_ms'] is not None:offsets[key][str(q['offset_ms'])]+=1
            a,f,n,g=[v.get(k) for k in ('anchor_ms','first_observed_open_ms','bars_observed','gap_transitions_observed')]
            # Do not mix configurations, anchor epochs, versions, sessions or archives.
            if q['reason'] not in ('CLOCK_CONTIGUOUS','LATE_FIRST_ONLY','LATE_FIRST_AND_GAPS','GAPS_ONLY') or not config or s['timeframe']!='5' or s['confirmed'] is not True or cfg['source']!='HLC3_CHART_VOLUME':
                c['recompute:UNAVAILABLE_METADATA']+=1;continue
            if v.get('reset') is True and f==op:
                opens[key][local_time(a,clock['exchange_timezone'])+' -> '+local_time(f,clock['exchange_timezone'])]+=1
            epochs[(identity,period,a,f)].append(dict(open=op,close=cl,first=f,n=n,g=g,reset=v.get('reset') is True,valid=q['valid'],conflict=conflict,price=chart['hlc3'],vol=chart['volume'],vwap=v['vwap'],sigma=v['sigma'],sum=v['sum_volume'],sha=digest,tz=clock['exchange_timezone']))
    p=ROOT/'private'
    cats={}
    for source,file in [('production','tv-v3-production-real.sqlite'),('canary','tv-rc34-xag-canary-146.sqlite')]:
        cats[source]=scan(p/file,p/'compact-packs',lambda x,m:add(source,x,m),source=='canary')
    for (identity,period,a,f),rows in epochs.items():
        key=(identity[0],period);recompute(rows,stats[key],gaps[key])
    aggregate=C.defaultdict(C.Counter)
    for (label,period),c in stats.items():aggregate[label.split('|')[0]+'|'+period].update(c)
    def flat(d):return {'|'.join(k):dict(v) for k,v in sorted(d.items())}
    return {'version':'R2-NEW.157','scope':'actual immutable archives; source clock gaps, not proof scheduled closure; no scientific promotion; archive matching source HLC3 not independent feed', 'catalogs':cats,'aggregate':{k:dict(v) for k,v in aggregate.items()},'cohorts':flat(stats),'offset_ms':flat(offsets),'observed_reset_local':flat(opens),'source_gap_local':flat(gaps),'duration_seconds':round(time.monotonic()-t0,3)}

if __name__=='__main__':
    os.nice(10);out=run();data=(json.dumps(out,indent=2,sort_keys=True)+'\n').encode()
    file=ROOT/'private/tv-qa-157/vwap-coverage.json'
    fd=os.open(file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    chosen={k:v for k,v in out['cohorts'].items() if any(s in k for s in ('FX:EURUSD|','OANDA:XAUUSD|','OANDA:XAGUSD|'))}
    print(json.dumps({'report_sha':sha(data),'catalogs':out['catalogs'],'aggregate':out['aggregate'],'chosen':chosen,'duration_seconds':out['duration_seconds']}))
