"""Independent checks, synthetic only. Usage: python audit_followup.py remura-fase10"""
import pathlib, sys, types
root=pathlib.Path(sys.argv[1]).resolve(); sys.path[:0]=[str(root),str(root/'tests')]
try: import pytest
except ImportError:
 p=types.ModuleType('pytest'); p.fixture=lambda *a,**kw:lambda f:f; p.mark=types.SimpleNamespace(parametrize=lambda *a,**kw:lambda f:f); sys.modules['pytest']=p
from test_data_provenance import patch, book_of, clean, ladder, wires, SOURCE, XAG
from test_parity_provenance import futures
from remura_provenance import Ledger
from remura_core.envelope_v3 import loads
import json
sent=lambda m:loads(m)['snapshot']['sent_clock_ms']
# A5 now fixed, but series is intentionally retrospective. Can an entirely future delivery change series boundaries?
fm=futures(simple=False,switch=(20,40),n=55)
fm=[patch(x,chart__volume_type='base') for x in fm]
selected=fm[10:12]+fm[13:15]
book,when=book_of(selected)
ids=list(when)
def lengths():return sorted(map(len,book.series('volume.chart',when).values()))
def cards():
 return [book.assess(e,when[e]).to_dict(True) for e in ids]
before=lengths(); cb=cards()
late=patch(fm[12],chart__futures_live_roll_epoch=1)
book.add(late,max(when.values())+1000)
ca=cards(); after=lengths()
print('late_delivery_series',before,after,'cards_same',cb==ca)
assert before==[4] and after==[2,2] and cb==ca
# A4: multiple deliveries known only in future, or undated versions, cannot modify previously attested cards.
bars=clean();
for b in bars:b.footprint=ladder(b)
x=wires(SOURCE,bars,XAG)[40]; t=sent(x); l=Ledger(); e=l.add(x,t+100)
card0=l.assess(e,t+500).to_dict(True); card0.pop('dopo_la_decisione')
for i in range(1,11): l.add(patch(x,chart__volume=loads(x)['chart']['volume']+i),t+1000+i)
card1=l.assess(e,t+500).to_dict(True); delayed=card1.pop('dopo_la_decisione')
assert card0==card1 and delayed=={'versioni_successive':10}
print('multiple_future_conflicts',delayed,'cards_same',card0==card1)
