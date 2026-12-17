import json,tempfile,unittest,sqlite3,zlib
from pathlib import Path
from collectors.myfxbook_sentiment import normalize,collect,setup,reserve,mark,Reject,DAY,INTERVAL
def raw(**fields):
    r={"name":"EURUSD","shortPercentage":55,"longPercentage":44,"shortVolume":10.25,"longVolume":8.1,"longPositions":3,"shortPositions":4,"totalPositions":2,"avgLongPrice":1.1,"avgShortPrice":1.2}
    r.update(fields)
    return json.dumps({"error":False,"message":"","symbols":[r]}).encode()
class Sentiment(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.db=Path(self.t.name)/"test.sqlite"
    def test_rounding_and_flags(self):
        r=normalize(raw())["EURUSD"]
        self.assertEqual(r["values"]["shortVolume"],"10.25")
        self.assertEqual(r["quality_flags"],["position_total_review"])
    def test_missing(self):
        r=normalize(raw(avgLongPrice=None))["EURUSD"]
        self.assertIsNone(r["values"]["avgLongPrice"])
        self.assertIn("missing_fields",r["quality_flags"])
    def test_invalid(self):
        for b in (raw(longPercentage=101),raw(longPositions=1.5),raw(shortVolume=float("nan")),raw(name="bad name"),b'{"error":true}',b'{"error":false,"error":true}'):
            with self.assertRaises((Reject,ValueError)):normalize(b)
    def test_capture_and_restore(self):
        start=1000000000000000000;calls=[]
        def fetch(method,params):calls.append(method);return raw()
        a=collect(self.db,"fixture",fetch=fetch,clock=lambda:start)
        b=collect(self.db,"fixture",fetch=fetch,clock=lambda:start+INTERVAL*10**9)
        self.assertEqual(a["status"],"ok");self.assertEqual(a["sha256"],b["sha256"])
        c=sqlite3.connect(self.db);self.addCleanup(c.close)
        self.assertEqual(c.execute("SELECT count(*) FROM snapshots").fetchone()[0],2)
        self.assertEqual(zlib.decompress(c.execute("SELECT compressed FROM snapshots").fetchone()[0]),raw())
        self.assertEqual(c.execute("SELECT count(*) FROM sentiment").fetchone()[0],2)
    def test_rolling_limit(self):
        setup(self.db)
        for i in range(72):self.assertTrue(reserve(self.db,100000+i*INTERVAL,str(i)))
        self.assertFalse(reserve(self.db,100000+71*INTERVAL+1,"early"))
        self.assertTrue(reserve(self.db,100000+DAY,"next"))
    def test_failed_attempt_reserved_and_429(self):
        def fetch(*a):raise Reject("http_429")
        a=collect(self.db,"fixture",fetch=fetch,clock=lambda:10**18)
        self.assertEqual(a["status"],"http_429")
        self.assertEqual(collect(self.db,"fixture",fetch=fetch,clock=lambda:10**18+INTERVAL*10**9)["status"],"quota_or_interval")
    def test_clock_reversal(self):
        setup(self.db);self.assertTrue(reserve(self.db,200000,"a"));self.assertFalse(reserve(self.db,199999,"b"))