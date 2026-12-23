"""Decompose .157 residuals against the identical production receipt cutoff.
Observed mismatch is not proof of feed error; archived bars may be earlier observations.
"""
import collections as C, json, math, os, time
from vwap_audit_157 import ROOT,scan,sha
from calendar_policy_157 import classify,transition,finite

def run():
    old=json.loads((ROOT/'private/tv-qa-157/vwap-coverage.json').read_text())
    cutoff=old['catalogs']['production']['receipt_cut_us'];n=0;epochs=C.defaultdict(list)
    def add(x,m):
        nonlocal n
        digest,sym,cl,recv,conflict,_,config=m
        if recv>cutoff:return
        n+=1;s=x['snapshot'];clock=x['clock'];chart=x['chart'];cfg=x['vwap_configuration'];op=s['bar_open_ms']
        label='|'.join((s['version'],chart['ticker_standard'],clock['chart_session'],cfg['effective_anchor_mode']))
        identity=(label,s['profile'],config,clock['exchange_timezone'])
        for period in ('day','week'):
            v=x['vwap_'+period];anchor=clock[('ny_' if cfg['effective_anchor_mode']=='NY17 FX' else 'feed_')+period+'_anchor_ms']
            q=classify(v,op,cl,anchor)
            if q['reason'] not in ('CLOCK_CONTIGUOUS','LATE_FIRST_ONLY','LATE_FIRST_AND_GAPS','GAPS_ONLY') or not config or s['timeframe']!='5' or s['confirmed'] is not True or cfg['source']!='HLC3_CHART_VOLUME':continue
            a,f,b,g=[v[k] for k in ('anchor_ms','first_observed_open_ms','bars_observed','gap_transitions_observed')]
            epochs[(identity,period,a,f)].append(dict(open=op,close=cl,first=f,n=b,g=g,reset=v.get('reset') is True,valid=q['valid'],conflict=conflict,price=chart['hlc3'],vol=chart['volume'],vwap=v['vwap'],sigma=v['sigma'],sum=v['sum_volume'],sha=digest,received_us=recv))
    p=ROOT/'private';scan(p/'tv-v3-production-real.sqlite',p/'compact-packs',add)
    assert n==old['catalogs']['production']['rows']
    overall=C.defaultdict(C.Counter);by_symbol=C.defaultdict(C.Counter);first=[];max_abs=C.defaultdict(dict)
    for (identity,period,a,f),rows in epochs.items():
        prev=None; complete=False;weight=mean=m2=0.0;seen_fail=False
        for r in sorted(rows,key=lambda x:(x['close'],x['sha'])):
            old_prev=prev
            if prev is None:complete=r['open']==r['first'] and r['n']==1 and r['g']==0 and r['reset']
            elif transition(prev,r) not in ('ADJACENT','SOURCE_GAP_OBSERVED') or r['reset']:complete=False
            prev=r
            if not r['valid'] or r['conflict'] or not finite(r['price']) or not finite(r['vol']) or r['vol']<0:complete=False
            if not complete:continue
            w=r['vol'];price=r['price']
            if w:
                new_weight=weight+w;delta=price-mean
                mean+=delta*w/new_weight;m2+=w*delta*(price-mean);weight=new_weight
            if weight<=0:continue
            sigma=math.sqrt(max(0,m2/weight));vt=max(1e-9,abs(r['vwap'])*1e-10);st=max(1e-8,abs(mean)*1e-9)
            diffs={'volume':weight-r['sum'],'vwap':mean-r['vwap'],'sigma':sigma-r['sigma']}
            fail=[]
            if not math.isclose(weight,r['sum'],rel_tol=1e-10,abs_tol=1e-6):fail.append('volume')
            if abs(diffs['vwap'])>vt:fail.append('vwap')
            if abs(diffs['sigma'])>st:fail.append('sigma')
            tag='+'.join(fail) if fail else 'MATCH';symkey=identity[0]+'|'+period
            for c in (overall[period],by_symbol[symkey]):
                c[tag]+=1
                if old_prev is not None and not math.isclose(r['sum']-old_prev['sum'],w,rel_tol=1e-10,abs_tol=1e-6):c['cumulative_volume_increment_disagrees']+=1
            if fail:
                for k,v in diffs.items():max_abs[symkey][k]=max(abs(v),max_abs[symkey].get(k,0))
                if not seen_fail:
                    first.append(dict(cohort=symkey,anchor_ms=a,first_ms=f,sha=r['sha'],close_ms=r['close'],original_received_us=r['received_us'],failure=tag,difference=diffs,reported_volume=r['sum'],reported_vwap=r['vwap'],reported_sigma=r['sigma'],increment_difference=(r['sum']-old_prev['sum']-w) if old_prev else None));seen_fail=True
    for period,c in overall.items():
        oldc=old['aggregate']['production|'+period]
        assert c['MATCH']==oldc['recompute:MATCH']
        assert sum(v for k,v in c.items() if k not in ('MATCH','cumulative_volume_increment_disagrees'))==oldc['recompute:MISMATCH']
    return {'receipt_cut_us':cutoff,'rows':n,'scope':'same original archive snapshot; residual decomposition, not cause proof','counts':{k:dict(v) for k,v in overall.items()},'by_symbol':{k:dict(v) for k,v in sorted(by_symbol.items())},'max_absolute_residual':dict(max_abs),'first_mismatch_per_epoch':first}

if __name__=='__main__':
    os.nice(10);t=time.monotonic();o=run();data=(json.dumps(o,indent=2,sort_keys=True)+'\n').encode()
    fd=os.open(ROOT/'private/tv-qa-157/vwap-residuals.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    print(json.dumps({'sha':sha(data),'counts':o['counts'],'first_mismatch_epochs':len(o['first_mismatch_per_epoch']),'chosen':{k:v for k,v in o['by_symbol'].items() if any(s in k for s in ('FX:EURUSD|','OANDA:XAUUSD|'))},'seconds':round(time.monotonic()-t,3)}))
