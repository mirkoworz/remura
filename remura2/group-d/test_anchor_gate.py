"""Synthetic independent tests for D.003 gate; requires original phase8 package for emulator only."""
import collections,copy,csv,io,json,pathlib,sys,types
root=pathlib.Path(sys.argv[1]).resolve();bundle=pathlib.Path(__file__).parent/'D003-native'
sys.path[:0]=[str(root/'tests'),str(root)]
try: import pytest
except ImportError:
    p=types.ModuleType('pytest');p.fixture=lambda **kw:lambda f:f;p.mark=types.SimpleNamespace(parametrize=lambda *a,**kw:lambda f:f);sys.modules['pytest']=p
import test_ombra_vwap as t
sys.path.insert(0,str(bundle));import verifica_ancore_d003 as G
b=t.history(); tags=[];counts={}
for T,key in [('D','day_key'),('W','week_key')]:
    n=0
    for i,x in enumerate(b):
        if i and getattr(x,key)!=getattr(b[i-1],key):
            tags.append({'T':T,'t':x.t,'i':i});n+=1
    counts[T]=n
meta={'schema':G.SCHEMA,'symbol':'OANDA:XAUUSD','tf':'5','standard':True,'first_time':b[0].t,'last_time':b[-1].t,'chart_bars':len(b),**counts}
reference='\n'.join([G.TAG+'RST|'+json.dumps(r) for r in tags]+[G.TAG+'SUM|'+json.dumps(meta)])
r=G.parse_reference(reference)
base=t.A.messages(t.execute(b))
checks=[]
def check(name,got,want):
    checks.append((name,got,want));print(name,got,'expected',want,flush=True);assert got==want
check('baseline',G.gate(base,r)['gate'],'SUPERATO_LIMITATO')
for T in 'DW':
    a=f'bool reset{T} = scope and not barstate.isfirst and not na(key{T}[1]) and key{T} != key{T}[1]'
    mut=t.A.messages(t.execute(b,source=t.PINE.replace(a,a+' and bar_index != 11040')))
    report=G.gate(mut,r)
    check('without_additional_gate_'+T,report['numerico'],'ACCETTATA')
    check('with_additional_gate_'+T,report['gate'],'NON_SUPERATO_ANCORAGGIO')
    print('DETAIL',json.dumps(report['dettaglio_ancore'][T]),flush=True)
# Intervallo diverso, un log non comparabile (non respingere la formula)
m=copy.deepcopy(meta);m['first_time']-=300000
ref2=G.parse_reference('\n'.join([G.TAG+'RST|'+json.dumps(x) for x in tags]+[G.TAG+'SUM|'+json.dumps(m)]))
check('different_historical_window',G.gate(base,ref2)['gate'],'INSUFFICIENTE')
# CSV corretto con inversione ordine
out=io.StringIO();w=csv.writer(out);w.writerow(['Data','Messaggio']);w.writerows([['irrelevant',x] for x in reference.splitlines()[::-1]])
check('csv_reordered',G.gate(base,G.parse_reference(out.getvalue()))['gate'],'SUPERATO_LIMITATO')
for name,raw in [('truncated', '\n'.join(reference.splitlines()[1:])),('duplicate',reference+'\n'+reference.splitlines()[0]),('two_runs',reference+'\n'+reference)]:
    try:G.parse_reference(raw);got='ACCEPTED'
    except (ValueError,TypeError):got='LOG_NON_VALIDO'
    check(name,got,'LOG_NON_VALIDO')
print('PASS',len(checks),'checks',flush=True)
