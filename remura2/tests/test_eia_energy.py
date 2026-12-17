import tempfile,unittest,json,zlib
from pathlib import Path
from collectors.eia_energy import normalize,collect,query,Reject
from engine.storage import Store
from engine.quota import QuotaManager
S="PET.WCESTUS1.W";A="2026-01-01";B="2026-12-17";T="2026-12-17T21:00:00Z";KEY="fixture_key_not_real_123456"
def fixture(**kw):
    r={"period":"2026-12-11","series":"WCESTUS1","series-description":"Fixture crude inventory","units":"MBBL","value":"123.45"}
    r.update(kw);return json.dumps({"response":{"total":"1","frequency":"weekly","dateFormat":"YYYY-MM-DD","data":[r]}}).encode()
class Energy(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        p=Path(self.t.name);self.archive=Store(p/"energy");s=Store(p/"main");s.init()
        q=p/"quota.json";q.write_text(json.dumps({"mode":"configured_live","live_providers":{"eia":{"daily_units":24,"window":"UTC calendar day"}}}));self.q=QuotaManager(s,q)
    def test_numeric(self):
        self.assertEqual(normalize(fixture(),S,A,B)[0][2],"123.45")
        self.assertEqual(normalize(fixture(value=-1.25),S,A,B)[0][2],"-1.25")
        self.assertIsNone(normalize(fixture(value=None),S,A,B)[0][2])
    def test_identity(self):
        with self.assertRaises(Reject):normalize(fixture(series="OTHER"),S,A,B)
    def test_scope(self):
        with self.assertRaises(Reject):normalize(fixture(period="2025-01-03"),S,A,B)
    def test_translator_full_history(self):
        r=json.loads(fixture());r["response"]["data"].append(dict(r["response"]["data"][0],period="1985-01-04"));r["response"]["total"]="2"
        self.assertEqual(len(normalize(json.dumps(r).encode(),S,A,B)),1)
        r["response"]["data"][1]["series"]="OTHER"
        with self.assertRaises(Reject):normalize(json.dumps(r).encode(),S,A,B)
    def test_pagination(self):
        r=json.loads(fixture());r["response"]["total"]="2"
        with self.assertRaises(Reject):normalize(json.dumps(r).encode(),S,A,B)
    def test_invalid(self):
        for v in ("NaN","1e9999",True):
            with self.assertRaises(Reject):normalize(fixture(value=v),S,A,B)
    def test_capture(self):
        r=collect(self.archive,self.q,KEY,S,A,B,transport=lambda *a:fixture(),clock=lambda:T)
        self.assertEqual(r["status"],"ok")
        self.assertEqual(collect(self.archive,self.q,KEY,S,A,B,transport=lambda *a:fixture(),clock=lambda:T)["status"],"already_captured")
        with self.archive.connect() as c:
            self.assertEqual(zlib.decompress(c.execute("SELECT compressed FROM eia_captures").fetchone()[0]),fixture())
            self.assertEqual(c.execute("SELECT count(*) FROM eia_values").fetchone()[0],1)
    def test_secret_echo(self):
        with self.assertRaises(Reject):collect(self.archive,self.q,KEY,S,A,B,transport=lambda *a:fixture(series_description=KEY),clock=lambda:T)
        with self.archive.connect() as c:self.assertEqual(c.execute("SELECT count(*) FROM eia_captures").fetchone()[0],0)
    def test_future(self):
        with self.assertRaises(Reject):query(S,A,"2026-12-18",T)