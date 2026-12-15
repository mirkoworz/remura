import unittest,tempfile,json
from pathlib import Path
from collectors.ecb_fx import normalize,collect,CURRENCIES
from engine.market_bars import validate_bar,cumulative_delta
from engine.storage import Store
from engine.quota import QuotaManager
T="2026-12-15T16:00:00Z"
U="2026-12-15T17:00:00Z"
def fixture(rate="1.15",day="2026-12-14",codes=CURRENCIES):
    return ('<Envelope xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref"><Cube><Cube time="'+day+'">'+''.join('<Cube currency="'+c+'" rate="'+rate+'"/>' for c in codes)+'</Cube></Cube></Envelope>').encode()
class TestECB(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.s=Store(self.root/"db.sqlite");self.s.init()
        p=self.root/"q.json";p.write_text(json.dumps({"mode":"configured_live","providers":{},"live_providers":{"ecb":{"daily_units":3,"window":"UTC calendar day"}}}))
        self.q=QuotaManager(self.s,p)
    def tearDown(self):self.tmp.cleanup()
    def run_fixture(self,rid="a",rate="1.15",now=T):return collect(self.s,self.q,rid,fetch=lambda:fixture(rate),now=lambda:now)
    def test_normalize(self):self.assertEqual(len(normalize(fixture(),T)),7)
    def test_incomplete(self):
        with self.assertRaises(ValueError):normalize(fixture(codes=CURRENCIES[:-1]),T)
    def test_invalid_rate(self):
        with self.assertRaises(ValueError):normalize(fixture("0"),T)
    def test_future(self):
        with self.assertRaises(ValueError):normalize(fixture(day="2026-12-16"),T)
    def test_xml_entity(self):
        with self.assertRaises(ValueError):normalize(b"<!DOCTYPE x []>"+fixture(),T)
    def test_insert(self):
        self.assertEqual(self.run_fixture()["inserted"],7)
        self.assertEqual(len(self.s.as_of("ecb","fx_reference_daily",T,synthetic=False)),7)
    def test_no_lookahead(self):
        self.run_fixture()
        self.assertEqual(self.s.as_of("ecb","fx_reference_daily","2026-12-15T15:59:59Z",synthetic=False),[])
    def test_duplicate(self):
        self.run_fixture()
        self.assertEqual(collect(self.s,self.q,"a",fetch=lambda:self.fail("network"),now=lambda:T)["status"],"duplicate")
    def test_revision(self):
        self.run_fixture();self.run_fixture("b","1.16",U)
        self.assertEqual(len(self.s.as_of("ecb","fx_reference_daily",U,synthetic=False)),14)
    def test_unchanged(self):
        self.run_fixture();self.assertEqual(self.run_fixture("b",now=U)["unchanged"],7)
    def test_budget(self):
        for i in range(3):self.run_fixture(str(i))
        self.assertEqual(collect(self.s,self.q,"extra",fetch=lambda:self.fail("network"),now=lambda:T)["status"],"denied")
class TestBars(unittest.TestCase):
    def bar(self,**changes):
        args=dict(start="2026-12-15T12:00:00Z",end="2026-12-15T12:15:00Z",received=T,interval_seconds=900,ohlc=["1","2",".9","1.5"],volume_kind="traded",volume_unit="base",volume="100",buy="60",sell="40",side_basis="exchange_aggressor")
        args.update(changes);return validate_bar(**args)
    def test_delta(self):self.assertEqual(self.bar()["delta"],"20")
    def test_estimated(self):self.assertEqual(self.bar(side_basis="estimated")["delta_kind"],"estimated")
    def test_tick_not_delta(self):
        b=self.bar(volume_kind="tick_count",volume_unit="ticks",buy=None,sell=None,side_basis=None)
        self.assertIsNone(b["delta"])
    def test_tick_rejected(self):
        with self.assertRaises(ValueError):self.bar(volume_kind="tick_count",volume_unit="ticks")
    def test_open_bar(self):
        with self.assertRaises(ValueError):self.bar(received="2026-12-15T12:14:00Z")
    def test_bad_ohlc(self):
        with self.assertRaises(ValueError):self.bar(ohlc=["1",".8",".9","1.5"])
    def test_bad_total(self):
        with self.assertRaises(ValueError):self.bar(buy="80")
    def test_cvd(self):
        b=self.bar(start="2026-12-15T12:15:00Z",end="2026-12-15T12:30:00Z")
        self.assertEqual(cumulative_delta([self.bar(),b]),["20","40"])
    def test_gap(self):
        b=self.bar(start="2026-12-15T12:30:00Z",end="2026-12-15T12:45:00Z")
        with self.assertRaises(ValueError):cumulative_delta([self.bar(),b])
    def test_mixed_basis(self):
        b=self.bar(start="2026-12-15T12:15:00Z",end="2026-12-15T12:30:00Z",side_basis="estimated")
        with self.assertRaises(ValueError):cumulative_delta([self.bar(),b])
