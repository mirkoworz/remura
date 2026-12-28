"""Independent, selective audit of FASE 008; no external runtime/market data."""
import collections, copy, hashlib, json, pathlib, sys, types, math
root=pathlib.Path(sys.argv[1]).resolve(); sys.path[:0]=[str(root/'tests'),str(root)]
try: import pytest
except ImportError:
    p=types.ModuleType('pytest'); p.fixture=lambda **kw:lambda f:f; p.mark=types.SimpleNamespace(parametrize=lambda *a,**kw:lambda f:f); sys.modules['pytest']=p
import test_ombra_vwap as t
from pine_exec.runtime import TA
A=t.A; bars=t.history(); baseline=t.execute(bars); m=A.messages(baseline); s=m['SUM'][0]
checks=[]
def check(id, got, want, extra=None):
    row={'id':id,'got':got,'want':want,'pass':got==want,'extra':extra}; checks.append(row); print(json.dumps(row,ensure_ascii=False),flush=True)
def verdict(mm):
    try: return A.judge(mm)['esito']
    except A.Bad: return 'LOG_NON_VALIDO'
def mutant(name, patch):
    # alter single known source expression in memory only, never modify package
    a,b=patch; assert t.PINE.count(a)==1
    mm=A.messages(t.execute(bars,source=t.PINE.replace(a,b)))
    got=verdict(mm); print('MUTANT',name,got,[(T,mm['SUM'][0][T]['resets'],mm['SUM'][0][T]['warmup']) for T in 'DW'],flush=True)
    return mm,got
check('baseline',verdict(m),'ACCETTATA',{T:{k:s[T][k] for k in ('observed','resets','warmup','compared','excluded','samples')} for T in 'DW'})
for key,value,expected in [('calendar','NY17','INSUFFICIENTE'),('calendar_input','Sessione simbolo','INSUFFICIENTE'),('supported','true','LOG_NON_VALIDO'),('criteria','0'*64,'LOG_NON_VALIDO'),('standard',False,'INSUFFICIENTE'),('symbol','OANDA:XAGUSD','INSUFFICIENTE')]:
    q=copy.deepcopy(m);q['SUM'][0][key]=value;check('context_'+key,verdict(q),expected)
q=copy.deepcopy(m);q['SUM'][0]['D']['max_check_norm']=1.0;check('numeric_precedence',verdict(q),'RESPINTA');q['SUM'][0]['calendar']='NY17';check('alien_precedence',verdict(q),'INSUFFICIENTE')
for T in 'DW':
  for key in ('observed','out_of_scope','warmup','invalid_period','no_volume','native_missing','centred_missing','negative_sigma','compared','unclassified','excluded','bars','one','flat','ok','missed','exclusion_episodes','exclusions_logged','samples','anomalies_logged'):
    for delta in (-1,1):
      q=copy.deepcopy(m); q['SUM'][0][T][key]+=delta; check(f'counter_{T}_{key}_{delta}',verdict(q),'LOG_NON_VALIDO')
# late anomalies, separate runs with native/centered and signed error, exact count per scope
real=TA.vwap
for name,raw,change,cls in [('native_missing',True,lambda w,u,l:(None,None,None),'native_missing'),('centred_missing',False,lambda w,u,l:(w,None,None),'centred_missing'),('negative_sigma',False,lambda w,u,l:(w,w-1e-11,l),'negative_sigma')]:
  def fake(self,site,src,anchor,mult):
    out=real(self,site,src,anchor,mult)
    return change(*out) if self.rt.idx==20000 and src is not None and (src>1000)==raw and out[0] is not None else out
  try:
    TA.vwap=fake; q=A.messages(t.execute(bars));d=q['SUM'][0]
    check('one_late_'+name,(verdict(q),[d[T][cls] for T in 'DW']),('INSUFFICIENTE',[1,1]))
  finally: TA.vwap=real
# Common anchor mutation: skip one reset at a specific internal trading day (at first bar of day 40, also weekly).
# The real source is correct on this synthetic fixture; test measures whether acceptance gate itself detects it.
mm,got=mutant('skip_internal_daily_reset',('bool resetD = scope and not barstate.isfirst and not na(keyD[1]) and keyD != keyD[1]','bool resetD = scope and not barstate.isfirst and not na(keyD[1]) and keyD != keyD[1] and bar_index != 11040'))
check('independent_daily_anchor_coverage',got,'NOT_ACCETTATA',{'anchor_count_baseline':s['D']['resets'],'anchor_count_mutant':mm['SUM'][0]['D']['resets'],'mutation_index':11040})
mm,got=mutant('skip_internal_weekly_reset',('bool resetW = scope and not barstate.isfirst and not na(keyW[1]) and keyW != keyW[1]','bool resetW = scope and not barstate.isfirst and not na(keyW[1]) and keyW != keyW[1] and bar_index != 11040'))
check('independent_weekly_anchor_coverage',got,'NOT_ACCETTATA',{'anchor_count_baseline':s['W']['resets'],'anchor_count_mutant':mm['SUM'][0]['W']['resets'],'mutation_index':11040})
# check integrity hashes of baseline vs candidate source and saved output
pathlib.Path(__file__).with_name('audit8_results.json').write_text(json.dumps(checks,indent=2,ensure_ascii=False));print('SUMMARY',sum(r['pass'] for r in checks),len(checks),flush=True)
