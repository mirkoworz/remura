"""R2-NEW.155 offline audit of immutable real production archive (hot and cold).
Observed packet quality, not true market coverage, feed correctness or a trading signal.
One fixed SQLite snapshot; cold packs streamed block-by-block without writes.
"""
import argparse, collections, hashlib, json, os, sqlite3, sys, time, zlib
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from decimal import Decimal as D
from contextlib import closing

ROOT=Path('/srv/remura2')
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'stage-r2-new-151'))
from reconcile_151 import assess, check_bar, number, loads
from engine import tv_science_v3_compact_pack as pack

TZ=ZoneInfo('Europe/Rome')
def sha(b):return hashlib.sha256(b).hexdigest()
def valid_num(v):
    try:return number(v).is_finite()
    except (ValueError,TypeError):return False

def classify(raw,meta):
    digest,symbol,close,receipt,conflict,fp,science,nbytes=meta
    if len(raw)!=nbytes or sha(raw)!=digest:raise ValueError('raw integrity')
    x=loads(raw);s=x['snapshot'];d=x['delta_qa'];chart=x['chart'];m=x['m1']['rows']
    if pack.v.archive_symbol(s['symbol'])!=symbol or s['bar_close_ms']!=close:raise ValueError('catalog identity')
    b=s['ohlc'];price=[b[k] for k in ('open','high','low','close')];m5=price+[chart['volume']]
    f=collections.Counter(packets=1)
    f['identity_conflicts']=int(bool(conflict))
    f['confirmed_realtime_m5']=int(s.get('confirmed') is True and s.get('realtime') is True and s.get('timeframe')=='5')
    f['price_valid']=int(all(valid_num(v) for v in price) and price[1]>=max(price[0],price[3]) and price[2]<=min(price[0],price[3]))
    f['volume_valid']=int(valid_num(chart['volume']) and chart['volume']>=0)
    f['m1_count5']=int(isinstance(m,list) and len(m)==5)
    f['m1_fewer_than5']=int(isinstance(m,list) and len(m)<5)
    f['m1_more_than5']=int(isinstance(m,list) and len(m)>5)
    f['m1_rows']=len(m)
    f['reported_m1_valid']=int(d.get('m1_valid') is True)
    f['reported_ohlc_match']=int(d.get('m1_m5_ohlc_match') is True)
    f['reported_volume_match']=int(d.get('m1_m5_volume_match') is True)
    f['reported_both_match']=int(f['reported_ohlc_match'] and f['reported_volume_match'])
    f['reported_delta_valid']=int(d.get('valid') is True)
    f['reported_science_eligible']=int(d.get('science_eligible') is True)
    f['catalog_science_claim']=int(science==1)
    f['footprint_complete_status']=int(fp=='COMPLETE_ARRAY')
    f['footprint_partial_size']=int(fp=='PARTIAL_SIZE_LIMIT')
    f['footprint_available']=int(s.get('footprint',{}).get('available') is True)
    f['footprint_totals_consistent']=int(d.get('footprint_totals_consistent') is True)
    for label,key in [('day','vwap_day'),('week','vwap_week')]:
        v=x.get(key,{})
        f['vwap_'+label+'_value_present']=int(valid_num(v.get('vwap')))
        f['vwap_'+label+'_anchor_contiguous']=int(v.get('anchor_open_observed') is True and v.get('coverage_contiguous_from_anchor') is True and v.get('valid_observed') is True)
    # Arrival latency is distinct from M5 close clock (delayed feeds and queueing).
    checked=None
    if f['m1_count5'] and f['confirmed_realtime_m5']:
        try:checked=assess(m,m5,s['bar_open_ms'],close,chart['mintick'])
        except (ValueError,TypeError,KeyError,IndexError):f['five_rows_unassessable']=1
    if checked is not None:
        f['assessable']=1
        o=checked['m1_m5_ohlc_match'];v=checked['m1_m5_volume_match']
        f['ohlc_match']=int(o);f['volume_match']=int(v);f['both_match']=int(o and v)
        f['flags_disagree']=int(o!=bool(f['reported_ohlc_match']) or v!=bool(f['reported_volume_match']))
        diff=list(map(D,checked['diff']))
        for k,q in zip(('open','high','low','close'),diff[:4]):f[k+'_mismatch']=int(abs(q)>number(chart['mintick'])/2)
        f['volume_below']=int(not v and diff[4]<0);f['volume_above']=int(not v and diff[4]>0)
        f['failed_both_criteria']=int(not(o and v))
        # Last M1 close == aggregated close. This is a symptom, not proof the last M1 changed.
        f['failed_with_last_close_mismatch']=int(not(o and v) and f['close_mismatch'])
    else:f['unassessable']=1
    return s['version'],chart['ticker_standard'],x['clock']['chart_session'],f,str(d.get('reason','UNKNOWN'))

def run(dbpath,packroot):
    t0=time.monotonic()
    stats=collections.defaultdict(collections.Counter);reasons=collections.defaultdict(collections.Counter)
    count=0;errors=[];cold=collections.defaultdict(dict);seen=set();hot=0;raw_total=0
    def add(raw,meta):
        nonlocal count,raw_total
        digest,symbol,close,receipt,conflict,fp,science,nbytes=meta
        if digest in seen:raise ValueError('duplicate raw '+digest)
        seen.add(digest);raw_total+=len(raw)
        ver,sym,session,fields,reason=classify(raw,meta)
        dt=datetime.fromtimestamp(close/1000,TZ)
        cohort=ver+'|'+sym+'|'+session
        for key in ('all','version:'+ver,'symbol:'+cohort,'hour:'+ver+'|'+dt.strftime('%H'),'date:'+ver+'|'+dt.strftime('%Y-%m-%d')):
            stats[key].update(fields);reasons[key][reason]+=1
        count+=1
    with closing(sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True)) as c:
        c.execute('PRAGMA query_only=ON');c.execute('BEGIN')
        catalog=c.execute('SELECT count(*),sum(compressed IS NULL),sum(identity_conflict),min(close_ms),max(close_ms),max(received_us),sum(raw_bytes) FROM packets').fetchone()
        assert c.execute('SELECT synthetic FROM metadata WHERE id=1').fetchone()==(0,)
        query='SELECT sha256,symbol,close_ms,received_us,identity_conflict,footprint_status,science_claim,raw_bytes'
        for *meta,name in c.execute(query+',cold_partition FROM packets WHERE compressed IS NULL'):
            cold[name][meta[0]]=meta
        for *meta,compressed in c.execute(query+',compressed FROM packets WHERE compressed IS NOT NULL'):
            raw=zlib.decompress(compressed)
            add(raw,meta);hot+=1
        c.rollback()
    # Immutable cold archives: one decompression per block; exact membership and receipt checked.
    for name,want in sorted(cold.items()):
        folder=packroot/name
        if len(name)!=75 or not folder.is_dir():raise ValueError('missing pack '+name)
        manifest=json.loads((folder/'manifest.json').read_text())
        if manifest['rows']!=len(want):raise ValueError('catalog pack count')
        with closing(sqlite3.connect((folder/'index.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as idx,(folder/'blocks.bin').open('rb') as stream:
            idx.execute('PRAGMA query_only=ON')
            if idx.execute('SELECT count(*) FROM packets').fetchone()[0]!=len(want):raise ValueError('pack index count')
            for bid,*fields in idx.execute('SELECT id,offset,packed,plain,sha,records FROM blocks ORDER BY id'):
                block=pack.unpack(stream,fields)
                positions={row[0].hex():row[1] for row in idx.execute('SELECT digest,pos FROM packets WHERE block=?',(bid,))}
                pos=0
                for _ in range(fields[-1]):
                    receipt,flag,n=pack.HEADER.unpack_from(block,pos)
                    end=pos+pack.HEADER.size+n
                    if not 0<n<=pack.v.MAX_BODY or end>len(block):raise ValueError('record bounds')
                    raw=block[pos+pack.HEADER.size:end]
                    digest=sha(raw);meta=want.pop(digest)
                    if positions.pop(digest)!=pos or receipt!=meta[3] or flag!=meta[4]:raise ValueError('record catalog')
                    add(raw,meta);pos=end
                if pos!=len(block) or positions:raise ValueError('block index coverage')
        if want:raise ValueError('missing pack raw')
        time.sleep(0.002)
    if count!=catalog[0] or raw_total!=catalog[6] or hot!=catalog[0]-catalog[1]:raise ValueError('total coverage')
    return {'version':'R2-NEW.155','scope':'all real production packets at fixed snapshot, no canary; no expected market calendar coverage claim',
            'catalog':{'rows':catalog[0],'cold':catalog[1],'hot':hot,'identity_conflicts':catalog[2],'first_close_ms':catalog[3],'last_close_ms':catalog[4],'receipt_cut_us':catalog[5],'raw_bytes':catalog[6],'packs':len(cold)},
            'sha_verified':count,'duration_seconds':round(time.monotonic()-t0,3),'groups':{k:dict(v) for k,v in sorted(stats.items())},'reasons':{k:dict(v) for k,v in sorted(reasons.items())}}

if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--db',type=Path,required=True);a.add_argument('--packs',type=Path,required=True);a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    os.nice(10);out=run(args.db,args.packs)
    data=(json.dumps(out,indent=2,sort_keys=True)+'\n').encode()
    fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    print(json.dumps({'report_sha':sha(data),'catalog':out['catalog'],'duration_seconds':out['duration_seconds'],'versions':{k:v for k,v in out['groups'].items() if k.startswith('version:')}}))
