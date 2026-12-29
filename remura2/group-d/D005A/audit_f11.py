import sys,pathlib,types,json
root=pathlib.Path(sys.argv[1]).resolve(); sys.path[:0]=[str(root),str(root/'tests')]
try:import pytest
except ImportError:
 p=types.ModuleType('pytest'); p.fixture=lambda *a,**kw:lambda f:f;p.mark=types.SimpleNamespace(parametrize=lambda *a,**kw:lambda f:f);sys.modules['pytest']=p
from test_data_provenance import clean,ladder,wires,SOURCE,XAG,patch,book_of
from test_parity_provenance import futures
from remura_provenance import Ledger
from remura_core.envelope_v3 import loads
bars=clean()
for b in bars:b.footprint=ladder(b)
x=wires(SOURCE,bars,XAG)[10:15]
def sent(m):return loads(m)['snapshot']['sent_clock_ms']
def notice(m):
 s=loads(m)['snapshot'];return json.dumps(dict(schema='remura.tv.flow.science.v3.codec1.error',reason='CORE_SIZE_LIMIT',symbol=s['symbol'],event_id=s['event_id'],bar_close_ms=s['bar_close_ms']))
def shape(groups):return [(len(g.points),g.reason,g.certain) for g in groups]
# valid envelope and CORE_SIZE_LIMIT notice for same event: both independently received before common cutoff
for receipt in (None,sent(x[2])+2):
 book,when=book_of(x); cutoff=max(when.values())+1000; eid=book.add(notice(x[2]),receipt)
 c=book.assess(eid,cutoff)
 print('A7 notice receipt', 'unknown' if receipt is None else 'attested','card',c.features['volume.chart'].verdict, c.features['volume.chart'].timing,'groups',shape(book.series_as_of('volume.chart',cutoff)))
# A6 from previous audit, exact causal result
fm=[patch(m,chart__volume_type='base') for m in futures(simple=False,switch=(20,40),n=55)]
book,when=book_of(fm[10:12]+fm[13:15]); t=max(when.values()); before=shape(book.series_as_of('volume.chart',t,when)); book.add(patch(fm[12],chart__futures_live_roll_epoch=1), t+1000); print('A6',before,shape(book.series_as_of('volume.chart',t,when)),shape(book.series_as_of('volume.chart',t+1000,when)))
