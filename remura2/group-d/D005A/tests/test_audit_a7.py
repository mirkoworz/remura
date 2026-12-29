"""Independent A7: a Pine size-error notice participates in the causal version boundary."""
import json
import pytest
from remura_core.envelope_v3 import loads
from remura_provenance import Ledger
from test_data_provenance import clean, ladder, wires, SOURCE, XAG, book_of

@pytest.fixture(scope='module')
def msgs():
    bars=clean()
    for b in bars: b.footprint=ladder(b)
    return wires(SOURCE,bars,XAG)[10:15]

def sent(m): return loads(m)['snapshot']['sent_clock_ms']
def notice(m):
    s=loads(m)['snapshot']
    return json.dumps(dict(schema='remura.tv.flow.science.v3.codec1.error',reason='CORE_SIZE_LIMIT',symbol=s['symbol'],event_id=s['event_id'],bar_close_ms=s['bar_close_ms']))
def shape(groups): return [(len(g.points),g.reason,g.certain) for g in groups]

@pytest.mark.parametrize('attested',[True,False])
def test_a7_conflicting_notice_splits(msgs,attested):
    b,when=book_of(msgs); t=max(when.values())+1000
    eid=b.add(notice(msgs[2]),sent(msgs[2])+2 if attested else None)
    assert b.assess(eid,t).features['volume.chart'].verdict==('ESCLUSA' if attested else 'ASTENSIONE')
    assert shape(b.series_as_of('volume.chart',t))==[(2,'INIZIO',True),(2,'PRECEDENTE_IN_CONFLITTO',attested)]

def test_a7_future_notice_does_not_change_past(msgs):
    b,when=book_of(msgs);t=max(when.values())
    before=b.series_as_of('volume.chart',t)
    b.add(notice(msgs[2]),t+1000)
    assert b.series_as_of('volume.chart',t)==before
    assert shape(b.series_as_of('volume.chart',t+1000))==[(2,'INIZIO',True),(2,'PRECEDENTE_IN_CONFLITTO',True)]

def test_a7_notice_attested_payload_undated(msgs):
    b=Ledger();
    for i,m in enumerate(msgs):b.add(m,None if i==2 else sent(m)+1)
    b.add(notice(msgs[2]),sent(msgs[2])+2)
    t=sent(msgs[-1])+1000
    assert shape(b.series_as_of('volume.chart',t))==[(2,'INIZIO',True),(2,'PRECEDENTE_IN_CONFLITTO',False)]

def test_a7_notice_only_is_a_gap_not_a_payload(msgs):
    b,when=book_of(msgs[:2]+msgs[3:]);t=max(when.values())+1000
    b.add(notice(msgs[2]),sent(msgs[2])+2)
    assert shape(b.series_as_of('volume.chart',t))==[(4,'INIZIO',True)]
    assert [len(g.points) for g in b.series_as_of('cvd.segment_cvd',t)]==[2,2]
