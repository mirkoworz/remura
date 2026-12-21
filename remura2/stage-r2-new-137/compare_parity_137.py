"""R2-NEW.137 — read-only comparison of personal Pine Logs; no network or order/alert actions."""
import argparse, copy, hashlib, importlib.util, json, re, sys
from pathlib import Path
from decimal import Decimal
STAGE=Path(__file__).resolve().parent
ROOT=STAGE.parent
sys.path.insert(0,str(ROOT))
from collectors.tv_watchlist_131 import PRODUCTION_COHORT
spec=importlib.util.spec_from_file_location('r2_validator_136',ROOT/'stage-r2-new-136/collectors/tradingview_science_v3.py')
v=importlib.util.module_from_spec(spec);sys.modules[spec.name]=v;spec.loader.exec_module(v)
MANIFEST=json.loads((STAGE/'payload-shape-137.json').read_text())
OLD,NEW='1.0.0-rc3.3','1.0.0-rc3.4'
MARKER='R2P137|'
CHUNK=1500
MAX_INPUT=2*1024*1024
MAX_BARS=12

def insist(ok, message):
    if not ok: raise ValueError(message)

def model_payload(raw,version,close):
    m=v.validate(raw)
    x=json.loads(raw,object_pairs_hook=v.pairs,parse_float=Decimal,parse_constant=v.invalid_constant)
    insist(m.symbol in PRODUCTION_COHORT,'outside approved feed')
    insist(m.close_ms==close and m.event.rsplit('|',1)[1]==version,'log header/packet mismatch')
    if m.schema==v.ERROR:return x
    s=x['snapshot'];ch=x['chart']
    insist(ch['ticker_standard']==m.symbol and ch['instrument_type'] in PRODUCTION_COHORT[m.symbol] and s['feed']==m.symbol.split(':')[0],'cohort mismatch')
    def shape(obj,prefix=''):
        if not isinstance(obj,dict): return {}
        keys=set(obj)
        if prefix=='footprint_detail':keys.discard('columns')
        d={prefix:sorted(keys)}
        for k,value in obj.items():
            if isinstance(value,dict):d.update(shape(value,k if not prefix else prefix+'.'+k))
        return d
    insist(shape(x)==MANIFEST,'wire shape incomplete or unexpected')
    insist(type(s['quality']['freshness_ms']) is int,'invalid freshness metadata')
    return x

def parse_logs(path,version):
    path=Path(path);insist(path.is_file() and path.stat().st_size<=MAX_INPUT,'invalid log file or too large')
    groups={}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if MARKER not in line:continue
        msg=line[line.index(MARKER):]
        bits=msg.split('|',6)
        insist(len(bits)==7 and bits[0]=='R2P137' and bits[1]==version,'malformed marker or wrong version')
        _,_,close,idx,total,length,chunk=bits
        insist(all(re.fullmatch(r'[0-9]{1,14}',s) for s in (close,idx,total,length)),'invalid log counters')
        close,idx,total,length=map(int,(close,idx,total,length))
        insist(946684800000<=close<4102444800000 and 1<=length<=36000 and 1<=idx<=total==(length+CHUNK-1)//CHUNK,'invalid log range')
        insist(len(chunk)==min(CHUNK,length-(idx-1)*CHUNK),'truncated or altered log chunk')
        g=groups.setdefault(close,{'total':total,'length':length,'parts':{}})
        insist(g['total']==total and g['length']==length and idx not in g['parts'],'inconsistent or duplicate log chunk; separate runs')
        g['parts'][idx]=chunk
        insist(len(groups)<=MAX_BARS,'too many bars; separate runs')
    insist(groups,'no R2P137 log records')
    packets={}
    for close,g in sorted(groups.items()):
        insist(set(g['parts'])==set(range(1,g['total']+1)),f'missing chunk at {close}')
        body=''.join(g['parts'][i] for i in range(1,g['total']+1)).encode('utf-8')
        x=model_payload(body,version,close)
        packets[close]=(x,hashlib.sha256(body).hexdigest())
    # One chart/session/config per run; changing chart mid-capture must not count as parity.
    cohort=set();config=set()
    for x,_ in packets.values():
        if x['schema']==v.SCHEMA:
            s=x['snapshot'];cohort.add((s['symbol'],s['feed'],s['profile'],x['clock']['chart_session']))
            config.add(str((x['configuration'],x['vwap_configuration'])))
        else:
            parts=x['event_id'].split('|');cohort.add((parts[0],parts[0].split(':')[0],parts[4],parts[1])) if not parts[0].startswith('=') else None
    insist(len(cohort)<=1 and len(config)<=1,'mixed symbols/session/config; separate runs')
    return packets

def archive_packets(path,new):
    from engine import tv_science_v3_storage_view as sv
    from engine import tv_science_v3_live_compact as a
    from engine import tv_science_v3_partitions as p
    from collectors import tradingview_science_v3 as legacy
    old={}
    with sv.view(Path(path)) as (c,obj):
        for close,(x,_) in new.items():
            event=(x['snapshot']['event_id'] if x['schema']==v.SCHEMA else x['event_id']).rsplit('|',1)[0]+'|'+OLD
            rows=c.execute((a.FULL if obj else p.SELECT)+' WHERE event_id=? LIMIT 2',(event,)).fetchall()
            insist(len(rows)<=1,'ambiguous existing archive event')
            if not rows:continue
            row=rows[0];insist(row[11]==0,'archive event conflict')
            raw=obj.raw(c,row) if obj else legacy.restore(row[13],row[12],row[0])
            digest=hashlib.sha256(raw).hexdigest();insist(digest==row[0],'archive checksum mismatch')
            old[close]=(model_payload(raw,OLD,close),digest)
    return old

def normalized(x):
    y=copy.deepcopy(x);s=y['snapshot'];ch=y['chart'];q=y['delta_qa']
    # Preserve exact event identity except the release suffix. Timing is transport metadata.
    s['event_id']=s['event_id'].rsplit('|',1)[0]
    del s['version'];del y['configuration']['indicator_version'];del y['cvd']['model']
    sent=s.pop('sent_clock_ms');fresh=s['quality'].pop('freshness_ms')
    index=ch.pop('bar_index_runtime');peak=q.pop('last_peak_bar_runtime')
    insist(type(index) is int and index>=0 and (peak is None or type(peak) is int and 0<=peak<=index),'invalid runtime index')
    # Relative distance is scientifically relevant; compare it rather than raw runtime indices.
    q['last_peak_age_bars']=None if peak is None else index-peak
    return y,dict(sent_clock_ms=sent,freshness_ms=fresh,freshness_clock_residual_ms=fresh-(sent-s['bar_close_ms']),bar_index_runtime=index,last_peak_bar_runtime=peak)

def differences(a,b,path='',out=None):
    if out is None:out=[]
    if isinstance(a,dict) and isinstance(b,dict):
        for k in sorted(set(a)|set(b)):
            pp=path+'.'+k if path else k
            if k not in a or k not in b:out.append(pp)
            else:differences(a[k],b[k],pp,out)
    elif isinstance(a,list) and isinstance(b,list):
        if len(a)!=len(b):out.append(path+'.length')
        for i,(l,r) in enumerate(zip(a,b)):differences(l,r,f'{path}[{i}]',out)
    elif type(a) is bool or type(b) is bool:
        if type(a) is not type(b) or a!=b:out.append(path)
    elif a is None or b is None:
        if a is not b:out.append(path)
    elif isinstance(a,(int,Decimal)) and isinstance(b,(int,Decimal)):
        if a!=b:out.append(path)
    elif type(a) is not type(b) or a!=b:out.append(path)
    return out

def coverage(x):
    return {'science_eligible':x['delta_qa']['science_eligible'] is True,
            'lookback_ready':x['delta_qa']['lookback_ready'] is True,
            'm1_complete':x['m1']['status']=='COMPLETE_ARRAY' and len(x['m1']['rows'])==5,
            'footprint_complete':x['snapshot']['footprint']['available'] is True and x['footprint_detail']['status']=='COMPLETE_ARRAY',
            'cvd_day_valid':x['cvd']['day_valid'] is True,
            'vwap_day_coverage':x['vwap_day']['coverage_contiguous_from_anchor'] is True,
            'vwap_week_coverage':x['vwap_week']['coverage_contiguous_from_anchor'] is True}

def compare(old,new,expected=3):
    insist(1<=expected<=MAX_BARS,'invalid expected count')
    pairs=[];missing_old=sorted(set(new)-set(old));missing_new=sorted(set(old)-set(new))
    for close in sorted(set(old)&set(new)):
        x,xhash=old[close];y,yhash=new[close]
        report={'close_ms':close,'old_sha256':xhash,'new_sha256':yhash}
        if x['schema']!=v.SCHEMA or y['schema']!=v.SCHEMA:
            pairs.append({**report,'status':'DIAGNOSTIC_INCOMPLETE'});continue
        xx,xmeta=normalized(x);yy,ymeta=normalized(y)
        diff=differences(xx,yy);cov=coverage(x);cov2=coverage(y)
        pairs.append({**report,'symbol':x['snapshot']['symbol'],'status':'MISMATCH' if diff else 'MATCH',
                      'difference_count':len(diff),'difference_paths':diff[:100],'old_coverage':cov,'new_coverage':cov2,
                      'timing_runtime_metadata':{'old':xmeta,'new':ymeta}})
    full_count=sum(p['status']=='MATCH' and all(p['old_coverage'][k] for k in ('science_eligible','lookback_ready','m1_complete','footprint_complete')) for p in pairs)
    dates=sorted(set(old)&set(new));contiguous=all(b-a==300000 for a,b in zip(dates,dates[1:]))
    if any(p['status']=='MISMATCH' for p in pairs):status='MISMATCH'
    elif missing_old or missing_new or len(pairs)!=expected or not contiguous or any(p['status']!='MATCH' for p in pairs):status='INCOMPLETE'
    elif full_count!=expected:status='EQUAL_OBSERVED_PARTIAL'
    else:status='EQUAL_OBSERVED_FULL'
    return {'status':status,'expected':expected,'pairs':pairs,'paired':len(pairs),'full_quality_pairs':full_count,'contiguous':contiguous,
            'missing_old':missing_old,'missing_new':missing_new,
            'limitation':'Observed packet parity only, not certification of historical coverage, repainting, runtime alert delivery, or pair universe.'}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True);source.add_argument('--old');source.add_argument('--archive')
    parser.add_argument('--new',required=True);parser.add_argument('--expected',type=int,default=3)
    args=parser.parse_args()
    try:
        new=parse_logs(args.new,NEW)
        old=parse_logs(args.old,OLD) if args.old else archive_packets(args.archive,new)
        result=compare(old,new,args.expected);result['baseline']='archive' if args.archive else 'logs'
    except (ValueError,OSError,v.Reject,KeyError,TypeError) as e:
        print(json.dumps({'status':'INVALID_CAPTURE','reason':str(e)},ensure_ascii=False));return 2
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['status']=='EQUAL_OBSERVED_FULL' else 1
if __name__=='__main__':raise SystemExit(main())
