import tempfile,unittest,sqlite3,json,http.client,threading,secrets
from pathlib import Path
from collectors.tradingview_receiver import Archive,Receiver,Reject,validate,MAX_BODY
def body(id="e1",payload=None):
    return json.dumps({"schema":"remura-tv-2","event_id":id,"alert_id":"test","emitted_at":"2026-12-16T12:00:00Z","payload":payload or {"test":1}}).encode()
class ArchiveTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.p=Path(t.name)/"test.sqlite";self.a=Archive(self.p,floor=0)
    def test_exact_bytes(self):
        b=body();self.assertEqual(self.a.accept(b,123),"archived")
        with sqlite3.connect(self.p) as c:self.assertEqual(c.execute("select received_us,body,synthetic from alerts").fetchone(),(123,b,1))
    def test_dedup(self):
        self.a.accept(body(),123);self.assertEqual(self.a.accept(body(),999),"duplicate")
        with sqlite3.connect(self.p) as c:self.assertEqual(c.execute("select count(*),min(received_us) from alerts").fetchone(),(1,123))
    def test_conflict(self):
        self.a.accept(body(),123)
        with self.assertRaises(Reject) as e:self.a.accept(body(payload={"test":2}),124)
        self.assertEqual(e.exception.status,409)
    def test_invalid(self):
        for b in (b"[]",b'{"schema":"x","schema":"y"}',b'{"x":NaN}',b"x"*(MAX_BODY+1)):
            with self.assertRaises(Reject):validate(b)
    def test_mode_separation(self):
        with self.assertRaises(ValueError):Archive(self.p,synthetic=False,floor=0)
    def test_capacity(self):
        self.a.cap=1
        with self.assertRaises(Reject) as e:self.a.accept(body(),1)
        self.assertEqual(e.exception.status,507)
    def test_private_mode(self):self.assertEqual(self.p.stat().st_mode&0o777,0o600)
    def test_http(self):
        token=secrets.token_hex(32)
        with Receiver(self.a,token) as srv:
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            try:
                def post(b=body(),auth=token,path="/v2/alerts",ctype="application/json"):
                    c=http.client.HTTPConnection("127.0.0.1",srv.server_port,timeout=2)
                    try:
                        c.request("POST",path,b,{"Authorization":"Bearer "+auth,"Content-Type":ctype})
                        r=c.getresponse();r.read();return r.status
                    finally:c.close()
                self.assertEqual(post(auth="wrong"),401)
                self.assertEqual(post(path="/bad"),404)
                self.assertEqual(post(ctype="text/plain"),415)
                self.assertEqual(post(b=b"{}"),400)
                self.assertEqual(post(),201)
                self.assertEqual(post(),200)
                self.assertEqual(post(b=body(payload={"test":3})),409)
                self.assertEqual(post(b=b"x"*(MAX_BODY+1)),413)
            finally:srv.shutdown();t.join(2)
