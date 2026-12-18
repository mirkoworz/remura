import json,tempfile,unittest,sqlite3,zlib,os
from pathlib import Path
from collectors.myfxbook_sentiment import normalize,collect,setup,reserve,mark,Reject,DAY,INTERVAL,probe,status,login_response,session_value,LOGIN_INTERVAL,SESSION_MAX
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
    def test_probe_no_archive(self):
        r=probe(self.db,"fixture",fetch=lambda *a:raw(),clock=lambda:10**18)
        self.assertEqual(r["status"],"ok")
        self.assertFalse(r["market_data_archived"])
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM snapshots").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT count(*) FROM sentiment").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT state FROM attempts").fetchone()[0],"probe_ok")
    def test_probe_shared_interval(self):
        probe(self.db,"fixture",fetch=lambda *a:raw(),clock=lambda:10**18)
        r=collect(self.db,"fixture",fetch=lambda *a:self.fail("unexpected request"),clock=lambda:10**18)
        self.assertEqual(r["status"],"quota_or_interval")
    def test_status_without_archive(self):
        p=Path(self.t.name)
        self.assertEqual(status(p)["session"],"absent")
        self.assertFalse((p/"myfxbook-sentiment.sqlite").exists())
    def test_status_counts(self):
        p=Path(self.t.name);db=p/"myfxbook-sentiment.sqlite"
        setup(db);os.chmod(db,0o600);reserve(db,100000,"a");mark(db,"a","login_ok")
        r=status(p,100001);self.assertEqual(r["attempts_24h"],1);self.assertEqual(r["retry_after_seconds"],1199)

    def test_login_diagnostics(self):
        for msg,expected in (("Wrong email/password","login_credentials"),("Please physically login to your account","login_web_verification"),("Required fields missing","login_required_fields"),("Unrecognized secret text","login_provider_rejected")):
            with self.assertRaisesRegex(Reject,"^"+expected+"$"):login_response(json.dumps({"error":True,"message":msg}).encode())
    def test_login_format(self):
        for raw in (b"<html>not JSON</html>",b'{"error":"false"}'):
            with self.assertRaisesRegex(Reject,"^login_response_format$"):login_response(raw)
        with self.assertRaisesRegex(Reject,"^login_session_type$"):login_response(b'{"error":false,"session":null}')
        self.assertEqual(login_response(b'{"error":false,"session":"fixture-token"}'),"fixture-token")

    def test_opaque_session(self):
        token="a+/b==:!$%&?~"+"z"*600
        self.assertEqual(login_response(json.dumps({"error":False,"session":token}).encode()),token)
        from urllib.parse import urlencode,parse_qs
        self.assertEqual(parse_qs(urlencode({"session":token}))["session"],[token])
    def test_invalid_opaque_session(self):
        for token in ("", "a\n", "a b", "a"* (SESSION_MAX+1)):
            with self.assertRaises(Reject):session_value(token)
    def test_manual_login_interval(self):
        setup(self.db)
        self.assertTrue(reserve(self.db,200000,"a",login=True))
        self.assertFalse(reserve(self.db,200000+LOGIN_INTERVAL-1,"b",login=True))
        self.assertTrue(reserve(self.db,200000+LOGIN_INTERVAL,"c",login=True))
        self.assertFalse(reserve(self.db,200000+LOGIN_INTERVAL+1,"probe"))
    def test_login_respects_429(self):
        setup(self.db);self.assertTrue(reserve(self.db,200000,"a",login=True))
        mark(self.db,"a","http_429")
        self.assertFalse(reserve(self.db,200000+LOGIN_INTERVAL,"b",login=True))
