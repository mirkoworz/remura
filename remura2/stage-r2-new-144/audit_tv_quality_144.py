"""R2-NEW.144: wallet-free, read-only archive QA census and bounded raw audit.
No source substitution, trade signals, repair, promotion, or production writes.
"""
import argparse, collections, datetime, hashlib, json, math, sqlite3, statistics, sys, time
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import tv_science_v3_storage_view as sv
from engine import tv_science_v3_live_compact as a
from engine import tv_science_v3_partitions as p
from collectors import tradingview_science_v3 as v
from collectors.tv_watchlist_131 import PRODUCTION_COHORT, WATCHLIST
START=1797849300000 # first complete watchlist burst, 21 Dec 2026 11:35 CET
MAX_META=25000
SAMPLE_PER_STRATUM=32
MAX_SAMPLE=2000
BATCH=4
META_SELECT="SELECT "+",".join(p.COLUMNS[:13])+" FROM packets"

def event_group(row):
    parts=row[1].rsplit('|',5)
    if len(parts)!=6 or parts[2]!='5' or int(parts[3])!=row[3]:
        raise ValueError('event/ledger identity mismatch')
    return (row[2],parts[1],parts[4],parts[5],row[7])

def feed_name(symbol):
    return symbol.split(':',1)[0]

def selected(rows,n):
    if n<1:raise ValueError('sample size')
    if len(rows)<=n:return list(rows)
    if n==1:return [rows[-1]]
    return [rows[(i*(len(rows)-1))//(n-1)] for i in range(n)]

def num(x):
    return type(x) in (int,float,Decimal) and Decimal(str(x)).is_finite()

def residual_fpc(v1,v2):
    if not num(v1) or not num(v2):return 'NOT_COMPARABLE_NUMERIC'
    exact=Decimal(str(v1))-Decimal(str(v2))
    if exact==0:return 'EQUAL_NUMERIC'
    return 'FP_GT_CHART' if exact>0 else 'FP_LT_CHART'

def stats_meta(rows):
    c=collections.Counter()
    f=collections.Counter()
    times=sorted({x[3] for x in rows})
    gaps=[b-a for a,b in zip(times,times[1:]) if b-a>300000]
    lag=[x[4]-x[3] for x in rows]
    transit=[x[5]/1000-x[4] for x in rows]
    for x in rows:
        c['packets']+=1;c['identity_conflicts']+=x[11]
        c['science_claim_true']+=x[10]==1;c['science_claim_false']+=x[10]==0
        c['science_claim_unknown']+=x[10] is None
        f[x[8]]+=1
    return {**dict(c),'footprint_status':dict(f),'first_close_ms':times[0] if times else None,
            'last_close_ms':times[-1] if times else None,'unique_close_count':len(times),
            'gap_transitions_observed_no_calendar':len(gaps),
            'nominal_m5_slots_between_observed_closes_not_missing_claim':sum(max(0,(g//300000)-1) for g in gaps),
            'lag_sent_minus_close_ms_median':statistics.median(lag) if lag else None,
            'received_minus_sent_ms_median':round(statistics.median(transit),1) if transit else None}

def quality(z):
    s=z['snapshot'];qa=z['delta_qa'];cv=z['cvd'];fp=s['footprint'];m1=z['m1']
    return {
        'science_eligible':qa['science_eligible'] is True,
        'lookback_ready':qa['lookback_ready'] is True,
        'm1_complete':m1['status']=='COMPLETE_ARRAY' and isinstance(m1['rows'],list) and len(m1['rows'])==5,
        'm1_m5_ohlc_match':qa['m1_m5_ohlc_match'] is True,
        'm1_m5_volume_match':qa['m1_m5_volume_match'] is True,
        'native_delta_valid':qa['valid'] is True,
        'fp_available':fp['available'] is True,
        'fp_complete':z['footprint_detail']['status']=='COMPLETE_ARRAY',
        'fp_totals_consistent':qa['footprint_totals_consistent'] is True,
        'fp_rows_consistent':qa['footprint_rows_consistent'] is True,
        'cvd_daily_valid':cv['day_valid'] is True,
        'cvd_continuous':cv['continuous'] is True,
        'cvd_eligible':cv['eligible'] is True,
        'vwap_day_coverage':z['vwap_day']['coverage_contiguous_from_anchor'] is True,
        'vwap_week_coverage':z['vwap_week']['coverage_contiguous_from_anchor'] is True,
        'fp_chart_numeric_relation':residual_fpc(fp['total'] if fp['available'] is True else None,z['chart']['volume']),
        'reason':qa['reason'],'event_type':s['event_type'],'volume_type':z['chart']['volume_type'],
    }

def stats_raw(samples):
    cnt=collections.Counter();reason=collections.Counter();relations=collections.Counter();types=collections.Counter()
    for x in samples:
        q=x['quality'];cnt['sampled']+=1
        for k,b in q.items():
            if type(b) is bool:cnt[k]+=b
        reason[q['reason']]+=1;relations[q['fp_chart_numeric_relation']]+=1;types[q['volume_type']]+=1
        cnt['science_true_fp_numeric_different']+=q['science_eligible'] and q['fp_chart_numeric_relation'] in ('FP_GT_CHART','FP_LT_CHART')
    return {**dict(cnt),'qa_reason':dict(reason),'fp_chart_numeric_relation':dict(relations),'chart_volume_type':dict(types)}

def audit(path,start=START,n=SAMPLE_PER_STRATUM):
    if not 1<=n<=SAMPLE_PER_STRATUM:raise ValueError('sample bounds')
    begin=time.monotonic();holds=[]
    t=time.monotonic()
    with sv.view(path) as (c,obj):
        # A single bounded lightweight metadata snapshot; no compressed blobs.
        rows=c.execute(META_SELECT+" WHERE close_ms>=? ORDER BY symbol,close_ms,sha256 LIMIT ?",(start,MAX_META+1)).fetchall()
        mode='compact' if obj else 'native'
    observed=datetime.datetime.now(datetime.timezone.utc).isoformat();holds.append(time.monotonic()-t)
    if len(rows)>MAX_META:raise ValueError('metadata cap exceeded; narrower window required')
    groups=collections.defaultdict(list);excluded=collections.Counter()
    for r in rows:
        g=event_group(r)
        if r[6]!=v.SCHEMA or g[3]!='1.0.0-rc3.3':
            excluded['other_schema_or_release']+=1;continue
        if r[2] not in PRODUCTION_COHORT:raise ValueError('unexpected exact symbol')
        groups[g].append(r)
    chosen=[r for g,rs in sorted(groups.items()) for r in selected(rs,n)]
    if len(chosen)>MAX_SAMPLE:raise ValueError('raw sample cap exceeded')
    raw=[];i=0
    while i<len(chosen):
        # Short read transactions only (ledger uses DELETE journal). No long-held read lock.
        for attempt in range(3):
            block=[];t=time.monotonic()
            try:
                with sv.view(path) as (c,obj):
                    for meta in chosen[i:i+BATCH]:
                        r=c.execute((a.FULL if obj else p.SELECT)+" WHERE sha256=?",(meta[0],)).fetchone()
                        if r is None or r[:13]!=meta:raise ValueError('immutable metadata changed during audit')
                        body=obj.raw(c,r) if obj else v.restore(r[13],r[12],r[0])
                        if hashlib.sha256(body).hexdigest()!=r[0]:raise ValueError('payload SHA disagreement')
                        z=json.loads(body,parse_float=Decimal)
                        q=quality(z)
                        if q['science_eligible']!=(r[10]==1):raise ValueError('science metadata mismatch')
                        block.append({'digest':r[0],'group':event_group(r),'close_ms':r[3],'quality':q})
                        if time.monotonic()-t>=.10:break
                break
            except sqlite3.OperationalError as e:
                if attempt==2 or not any(k in str(e).lower() for k in ('busy','locked')):raise
                time.sleep(.10)
            finally:holds.append(time.monotonic()-t)
        if not block:raise ValueError('empty audit batch')
        raw.extend(block);i+=len(block);time.sleep(.01)
    by_exact=collections.defaultdict(list);by_feed=collections.defaultdict(list)
    by_exact_samples=collections.defaultdict(list);by_feed_samples=collections.defaultdict(list);by_group_samples=collections.defaultdict(list)
    for g,rs in groups.items():by_exact[g[0]].extend(rs);by_feed[feed_name(g[0])].extend(rs)
    for x in raw:
        g=x['group'];by_exact_samples[g[0]].append(x);by_feed_samples[feed_name(g[0])].append(x);by_group_samples[g].append(x)
    # No merging of exact feeds or session/config strata; feed aggregates are supplementary.
    strata=[]
    for g,rs in sorted(groups.items()):
        strata.append({'identity':g,'census':stats_meta(rs),'sample':stats_raw(by_group_samples[g])})
    def aggregate(by_rows,by_samples):
        return {key:{'census':stats_meta(rs),'sample':stats_raw(by_samples[key])} for key,rs in sorted(by_rows.items())}
    # Gap statistics for mixed cohorts are not meaningful; only retain per-stratum gaps.
    all_rows=[r for rs in groups.values() for r in rs]
    def mixed_meta(rs):
        z=stats_meta(rs)
        for k in ('unique_close_count','gap_transitions_observed_no_calendar','nominal_m5_slots_between_observed_closes_not_missing_claim'):z.pop(k,None)
        return z
    by_feed_result={key:{'census':mixed_meta(rs),'sample':stats_raw(by_feed_samples[key])} for key,rs in sorted(by_feed.items())}
    exact=aggregate(by_exact,by_exact_samples)
    for key in exact:
        if sum(g[0]==key for g in groups)>1:exact[key]['census']=mixed_meta(by_exact[key])
    return {'version':'R2-NEW.144','scope':{'start_close_ms':start,'observed_utc':observed,'storage':mode,'release':'1.0.0-rc3.3','rows_excluded':dict(excluded),'selection':'evenly spaced chronological indices incl endpoints per exact symbol/session/profile/release/config stratum','sample_cap_per_stratum':n,'actual_exact_symbols':len(exact),'configured_watchlist_symbols':len(WATCHLIST)},
        'overall':{'census':mixed_meta(all_rows),'sample':stats_raw(raw)},'by_exact_symbol':exact,'by_feed':by_feed_result,'strata':strata,'sample_manifest':raw,
        'performance':{'elapsed_seconds':round(time.monotonic()-begin,3),'max_observed_read_scope_ms':round(max(holds)*1000,3),'read_scopes':len(holds)},
        'limitations':['Census counts only archived RC3.3 packets; not delivery or exchange session coverage. Gaps are nominal intervals, not proof of missing alerts.','Raw sample is bounded and deterministic, not a random population estimate.','QA flags are reported by original validated envelope; not an independent trading or aggressor classification.','FP/chart numeric relation is diagnostic only; not a validity gate or proof that sources have equivalent semantics.','No fill, correction, replacement, promotion, or production writes.']}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',required=True);parser.add_argument('--start-ms',type=int,default=START);parser.add_argument('--sample-per-stratum',type=int,default=SAMPLE_PER_STRATUM)
    args=parser.parse_args()
    print(json.dumps(audit(Path(args.archive),args.start_ms,args.sample_per_stratum),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
