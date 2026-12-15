import unittest,tempfile,json
from pathlib import Path
from datetime import datetime,timezone
from collectors.bitstamp_m15 import normalize,collect
from engine.fx_status import snapshot
from engine.storage import Store
from engine.quota import QuotaManager
T="2026-12-15T15:00:00Z"
U="2026-12-15T15:01:00Z"
def ts(s):return str(int(datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()))
def fixture(*,start="2026-12-15T14:45:00Z",pair="EUR/USD",volume="100",close="1.15",duplicate=False):
    row={"timestamp":ts(start),"open":"1.14","high":"1.16","low":"1.13","close":close,"volume":volume}
    return json.dumps({"data":{"pair":pair,"ohlc":[row,row] if duplicate else [row]}}).encode()
class TestM15(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.s=Store(self.root/"db.sqlite");self.s.init()
        p=self.root/"q.json";p.write_text(json.dumps({"mode":"configured_live","providers":{},"live_providers":{"bitstamp":{"daily_units":3,"window":"UTC calendar day"}}}))
        self.q=QuotaManager(self.s,p)
    def tearDown(self):self.tmp.cleanup()
    def run_fixture(self,rid="one",raw=None,now=T):return collect(self.s,self.q,rid,fetch=lambda:raw or fixture(),now=lambda:now)
    def test_closed(self):
        row=next(iter(normalize(fixture(),T,T).values()))
        self.assertEqual(row["volume_kind"],"traded");self.assertIsNone(row["delta"])
    def test_open(self):
        with self.assertRaises(ValueError):normalize(fixture(start=T),T,T)
    def test_wrong_market(self):
        with self.assertRaises(ValueError):normalize(fixture(pair="BTC/USD"),T,T)
    def test_duplicate_bar(self):
        with self.assertRaises(ValueError):normalize(fixture(duplicate=True),T,T)
    def test_negative_volume(self):
        with self.assertRaises(ValueError):normalize(fixture(volume="-1"),T,T)
    def test_zero_volume(self):self.assertEqual(self.run_fixture(raw=fixture(volume="0"))["zero_volume"],1)
    def test_revision(self):
        self.run_fixture();self.run_fixture("two",fixture(close="1.155"),U)
        self.assertEqual(len(self.s.as_of("bitstamp","ohlcv_m15",U,synthetic=False)),2)
    def test_unchanged(self):
        self.run_fixture();self.assertEqual(self.run_fixture("two",now=U)["unchanged"],1)
    def test_no_lookahead(self):
        self.run_fixture();self.assertEqual(self.s.as_of("bitstamp","ohlcv_m15","2026-12-15T14:59:59Z",synthetic=False),[])
    def test_quota(self):
        for i in range(3):self.run_fixture(str(i))
        self.assertEqual(collect(self.s,self.q,"extra",fetch=lambda:self.fail("network"),now=lambda:T)["status"],"denied")
    def test_duplicate_request(self):
        self.run_fixture();self.assertEqual(collect(self.s,self.q,"one",fetch=lambda:self.fail("network"),now=lambda:T)["status"],"duplicate")
class TestFxExport(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=Store(Path(self.tmp.name)/"db.sqlite");self.s.init()
    def tearDown(self):self.tmp.cleanup()
    def add(self,day="2026-12-14",rate="1.1",rev=0,received=T,synthetic=False):
        self.s.observe("ecb","EURUSD","fx_reference_daily",day+"T00:00:00Z",received,received,{"kind":"official_reference_rate","rate":rate},revision=rev,synthetic=synthetic)
    def snap(self,t=T):return snapshot(self.s.path,datetime.fromisoformat(t.replace("Z","+00:00")))
    def usd(self,t=T):return next(p for p in self.snap(t)["pairs"] if p["pair"]=="EURUSD")
    def test_missing(self):self.assertEqual(self.usd()["state"],"missing")
    def test_latest_revision(self):
        self.add();self.add(rate="1.2",rev=1,received=U)
        self.assertEqual(self.usd()["latest"]["rate"],"1.1")
        self.assertEqual(self.usd(U)["latest"]["rate"],"1.2")
        self.assertEqual(len(self.usd(U)["history"]),1)
    def test_synthetic_excluded(self):
        self.add(synthetic=True);self.assertEqual(self.usd()["state"],"missing")
    def test_age(self):
        self.add(day="2026-12-09");self.assertEqual(self.usd()["state"],"review_required")
