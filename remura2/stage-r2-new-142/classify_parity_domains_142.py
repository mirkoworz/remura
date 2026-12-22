"""Read-only input-domain diagnostics on top of the unchanged .137 comparator.
A path associated with a differing input is NOT proof of causation.
No normalization, correction, tolerance, or promotion gate is added.
"""
import argparse, json, re, sys, hashlib
from pathlib import Path
STAGE=Path(__file__).resolve().parent
BASE=STAGE.parent/'stage-r2-new-137'
PIN='3dbc8caff83d7ba471f3b6050e39098f612cbe0d4b7af42837e761094c8a68fa'
if hashlib.sha256((BASE/'compare_parity_137.py').read_bytes()).hexdigest()!=PIN:
    raise RuntimeError('canonical comparator changed')
sys.path.insert(0,str(BASE))
import compare_parity_137 as c

FP_NATIVE=('buy','sell','delta','total','poc','vah','val','available')
M1_PATHS=frozenset(('delta_qa.m1_m5_ohlc_match','delta_qa.m1_minus_m5_volume','delta_qa.m1_total_volume',
    'delta_qa.native_close_raw','delta_qa.reason','delta_qa.valid','snapshot.delta_intrabar',
    'snapshot.delta_intrabar_ratio','snapshot.quality.has_intrabar_delta','snapshot.signed_result_atr',
    'cvd_quality.reason'))
FP_PATHS=frozenset(('delta_qa.footprint_buy_sum','delta_qa.footprint_sell_sum',
    'snapshot.footprint.delta_pct',*(f'snapshot.footprint.{k}' for k in FP_NATIVE)))
RX_M1=re.compile(r'm1\.rows\[\d+\]\[\d+\]')
RX_FP=re.compile(r'footprint_detail\.rows\[\d+\]\[\d+\]')

def input_flags(x,y):
    # Compare observed raw inputs, not inferred hidden provider state.
    fx=x['snapshot']['footprint']; fy=y['snapshot']['footprint']
    return {
        'm1':x['m1']!=y['m1'],
        'footprint':x['footprint_detail']!=y['footprint_detail'] or any(fx[k]!=fy[k] for k in FP_NATIVE),
        'm5':any(x['snapshot']['ohlc'][k]!=y['snapshot']['ohlc'][k] for k in ('open','high','low','close')) or x['chart']['volume']!=y['chart']['volume'],
        'configuration':{k:v for k,v in x['configuration'].items() if k!='indicator_version'}!={k:v for k,v in y['configuration'].items() if k!='indicator_version'} or x['vwap_configuration']!=y['vwap_configuration']
    }

def classify_paths(paths, flags):
    associated={'m1':[],'footprint':[]}; residual=[]
    for p in paths:
        if flags['m1'] and (p in M1_PATHS or RX_M1.fullmatch(p)):
            associated['m1'].append(p)
        elif flags['footprint'] and (p in FP_PATHS or RX_FP.fullmatch(p)):
            associated['footprint'].append(p)
        else:
            residual.append(p)
    if not paths:
        label='MATCH'
    elif residual:
        label='UNEXPLAINED_RESIDUAL'
    elif any(flags.values()):
        label='OBSERVED_INPUT_ASSOCIATED_DIFFERENCES'
    else:
        label='UNEXPLAINED_RESIDUAL'
    return {'classification':label,'input_flags':flags,'associated_paths':associated,
            'residual_paths':residual,'difference_count':len(paths)}

def analyze(old,new,expected):
    canonical=c.compare(old,new,expected)
    rows=[]
    for p in canonical['pairs']:
        t=p['close_ms'];x=old[t][0];y=new[t][0]
        if x['schema']!=c.v.SCHEMA or y['schema']!=c.v.SCHEMA:
            rows.append({'close_ms':t,'classification':'DIAGNOSTIC_INCOMPLETE'});continue
        nx,_=c.normalized(x);ny,_=c.normalized(y)
        diff=c.differences(nx,ny)
        if len(diff)!=p['difference_count']:
            raise ValueError('canonical difference count disagreement')
        row=classify_paths(diff,input_flags(x,y))
        # Never treat association as canonical equality or suppress any difference.
        rows.append({'close_ms':t,'canonical_status':p['status'],**row})
    return {'canonical':canonical,'domains':rows,
            'limitation':'Observed input associations only; neither causation nor scientific equivalence inferred. Canonical status and promotion gate unchanged.'}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old',required=True);parser.add_argument('--new',required=True)
    parser.add_argument('--expected',type=int,default=3);args=parser.parse_args()
    result=analyze(c.parse_logs(args.old,c.OLD),c.parse_logs(args.new,c.NEW),args.expected)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['canonical']['status']=='EQUAL_OBSERVED_FULL' else 1

if __name__=='__main__':raise SystemExit(main())
