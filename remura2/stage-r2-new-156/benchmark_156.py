"""R2-NEW.156 real archived benchmark, read-only; no live provider/cloud calls."""
import collections,hashlib,json,os,sqlite3,sys,time,zlib
from pathlib import Path
from contextlib import closing
ROOT=Path('/srv/remura2');sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'stage-r2-new-151'))
from engine.tv_science_v3_compact_pack import get
from footprint_codec_bench_151 import encode_front,decode_front,compact_json
from footprint_codec_156 import encode,decode,choose,legacy,compact,ENCODING

def summarize(items):
    return {'packets':len(items),'rows':sum(x['stored_rows'] for x in items),
        'legacy_rows_bytes':sum(x['legacy_bytes'] for x in items),'stream_rows_bytes':sum(x['stream_bytes'] for x in items),
        'front_rows_bytes':sum(x['front_bytes'] for x in items),'adaptive_rows_bytes':sum(x['adaptive_bytes'] for x in items),
        'original_envelope_bytes':sum(x['raw_bytes'] for x in items),'adaptive_envelope_bytes':sum(x['simulated_envelope_bytes'] for x in items),
        'adaptive_stream_packets':sum(x['choice']==ENCODING for x in items),'partial_originals':sum(x['status']!='COMPLETE_ARRAY' for x in items),
        'actual_total_rows_reported':sum(x['total_rows'] for x in items),
        'synthetic_8k_legacy_rows':sum(x['forced_8k_legacy_rows'] for x in items),'synthetic_8k_adaptive_rows':sum(x['forced_8k_adaptive_rows'] for x in items)}
def assess(raw,digest,selection):
    if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('raw SHA')
    z=json.loads(raw,parse_int=str,parse_float=str);f=z['footprint_detail']
    if not isinstance(f['rows'],list) or not f['rows']:raise ValueError('empty selected rows')
    rows=[[('null' if t is None else t) for t in r[:6]]+r[6:] for r in f['rows']]
    if len(rows)!=int(f['sent_rows']):raise ValueError('stored count')
    old=legacy(rows);assert old.encode() in raw
    core=raw.rfind(b',"footprint_detail":');assert core>0
    budget=max(0,36000-core-512)
    obj,n=encode(rows)
    assert n==len(rows) and decode(obj,n)==rows
    stream=compact(obj)
    front=encode_front(rows);assert decode_front(front)==rows
    fr=compact_json(front)
    best=choose(rows,budget);assert best['sent_rows']==len(rows)
    if best['encoding']==ENCODING:assert decode(json.loads(best['text']),len(rows))==rows
    elif best['encoding']=='legacy':assert best['text']==old
    else:raise ValueError('empty choice')
    # This is byte accounting only, not a compatible live v3 envelope.
    simulated=len(raw)-len(old)+len(best['text']);assert simulated<=len(raw)<=36000
    forced=choose(rows,8000)
    old_cost=2;old_n=0
    for r in rows:
        k=len(legacy([r]))-2+bool(old_n)
        if old_cost+k>8000:break
        old_cost+=k;old_n+=1
    assert forced['sent_rows']>=old_n
    return {'sha':digest,'selection':selection,'symbol':z['chart']['ticker_standard'],'version':z['snapshot']['version'],
      'close_ms':int(z['snapshot']['bar_close_ms']),'status':f['status'],'stored_rows':len(rows),'total_rows':int(f['total_rows']),
      'legacy_bytes':len(old),'stream_bytes':len(stream),'front_bytes':len(fr),'adaptive_bytes':len(best['text']),'choice':best['encoding'],
      'raw_bytes':len(raw),'simulated_envelope_bytes':simulated,'row_budget':budget,
      'forced_8k_legacy_rows':old_n,'forced_8k_adaptive_rows':forced['sent_rows']}
def run():
    t=time.monotonic();items=[]
    p=ROOT/'private'
    with closing(sqlite3.connect((p/'tv-rc34-xag-canary-146.sqlite').as_uri()+'?mode=ro',uri=True)) as c:
        for digest,compressed in c.execute('SELECT sha256,compressed FROM packets ORDER BY close_ms'):
            items.append(assess(zlib.decompress(compressed),digest,'canary_all'))
    with closing(sqlite3.connect((p/'tv-v3-production-real.sqlite').as_uri()+'?mode=ro',uri=True)) as c:
        c.execute('PRAGMA query_only=ON');c.execute('BEGIN')
        cutoff=c.execute('SELECT max(received_us) FROM packets').fetchone()[0]
        # All existing partials with positive stored rows, plus latest and largest complete per symbol.
        chosen={}
        for digest, in c.execute("SELECT sha256 FROM packets WHERE footprint_status IN ('PARTIAL_SIZE_LIMIT','PARTIAL_COUNT_LIMIT')"):
            chosen[digest]='partial_all'
        for order,tag in [('close_ms DESC,sha256','complete_latest'),('raw_bytes DESC,sha256','complete_largest')]:
            for digest, in c.execute("SELECT sha256 FROM (SELECT sha256,row_number() OVER(PARTITION BY symbol ORDER BY "+order+") AS rn FROM packets WHERE footprint_status='COMPLETE_ARRAY') WHERE rn=1"):
                chosen.setdefault(digest,tag)
        for digest,selection in chosen.items():
            compressed,folder,size=c.execute('SELECT compressed,cold_partition,raw_bytes FROM packets WHERE sha256=?',(digest,)).fetchone()
            raw=zlib.decompress(compressed) if compressed is not None else get(p/'compact-packs'/folder,digest)[1]
            assert len(raw)==size
            items.append(assess(raw,digest,selection))
        c.rollback()
    groups=collections.defaultdict(list)
    for x in items:
        groups['all'].append(x);groups[x['selection']].append(x);groups['symbol:'+x['symbol']].append(x)
    return {'version':'R2-NEW.156','receipt_cut_us':cutoff,'scope':'selected actual stored rows only; omitted rows not recoverable; 8k budget controlled simulation',
      'duration_seconds':round(time.monotonic()-t,3),'groups':{k:summarize(v) for k,v in sorted(groups.items())},'packets':items}

if __name__=='__main__':
    os.nice(10);out=run();data=(json.dumps(out,indent=2,sort_keys=True)+'\n').encode()
    file=ROOT/'private/tv-qa-156/codec-benchmark.json'
    fd=os.open(file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    print(json.dumps({'report_sha':hashlib.sha256(data).hexdigest(),'duration_seconds':out['duration_seconds'],
      'receipt_cut_us':out['receipt_cut_us'],'groups':{k:v for k,v in out['groups'].items() if not k.startswith('symbol:') or k in ('symbol:OANDA:XAGUSD','symbol:OANDA:XAUUSD','symbol:FX:EURUSD')}}))
