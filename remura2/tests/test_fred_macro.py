import json,tempfile,unittest,sqlite3,zlib
from pathlib import Path
from collectors.fred_macro import normalize,collect,params,Reject
from engine.storage import Store
from engine.quota import QuotaManager
A="2026-01-01";B="2026-12-17";V=B;T="2026-12-17T20:00:00Z";S="CPIAUCSL"
def meta():
    return json.dumps({"realtime_start":V,"realtime_end":V,"seriess":[{"id":S,"frequency_short":"M","title":"Fixture CPI","units":"Index","seasonal_adjustment":"SA","last_updated":"2026-12-10"}]}).encode()
def raw(values=("10.25","."),**kw):
    d={"realtime_start":V,"realtime_end":V,"count":len(values),"offset":0,"units":"lin","output_type":1,"observations":[{"date":"2026-01-01" if i==0 else "2026-02-01","realtime_start":V,"realtime_end":V,"value":v} for i,v in enumerate(values)]};d.update(kw);return json.dumps(d).encode()
class Macro(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        p=Path(self.t.name);self.archive=Store(p/"macro");main=Store(p/"main");main.init();q=p/"quota.json";q.write_text(json.dumps({"mode":"configured_live","live_providers":{"fred":{"daily_units":48,"window":"UTC calendar day"}}}));self.q=QuotaManager(main,q)
    def test_exact_and_missing(self):
        rows=normalize(raw(),S,"snapshot",A,B,V)
        self.assertEqual([r[-1] for r in rows],["10.25",None])
    def test_negative(self):
        self.assertEqual(normalize(raw(("-0.4",)),S,"snapshot",A,B,V)[0][-1],"-0.4")
    def test_invalid(self):
        for r in (raw(("NaN",)),raw(count=3),raw(output_type=4),raw(realtime_start="2026-12-16"),raw(("1e9999",))):
            with self.assertRaises(Reject):normalize(r,S,"snapshot",A,B,V)
    def test_future_vintage(self):
        with self.assertRaises(Reject):params(S,"snapshot",A,"2026-12-18","2026-12-18",T)
    def test_metadata(self):
        self.assertEqual(normalize(meta(),S,"metadata",A,B,V),[])
        with self.assertRaises(Reject):normalize(meta(),"DFF","metadata",A,B,V)
    def test_capture(self):
        f=lambda kind,*a:meta() if kind=="metadata" else raw()
        args=(self.archive,self.q,"fixture",S)
        self.assertEqual(collect(*args,"snapshot",A,B,V,fetch=f,clock=lambda:T)["status"],"metadata_required")
        self.assertEqual(collect(*args,"metadata",A,B,V,fetch=f,clock=lambda:T)["status"],"ok")
        self.assertEqual(collect(*args,"snapshot",A,B,V,fetch=f,clock=lambda:T)["rows"],2)
        self.assertEqual(collect(*args,"snapshot",A,B,V,fetch=f,clock=lambda:T)["status"],"already_captured")
        with self.archive.connect() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM fred_values").fetchone()[0],2)
            self.assertEqual(zlib.decompress(c.execute("SELECT compressed FROM fred_captures WHERE kind='snapshot'").fetchone()[0]),raw())
        with self.q.store.connect() as c:self.assertEqual(c.execute("SELECT used FROM budgets").fetchone()[0],2)
    def test_failure_counted(self):
        def f(*a):raise Reject("http_429")
        args=(self.archive,self.q,"fixture",S,"metadata",A,B,V)
        with self.assertRaises(Reject):collect(*args,fetch=f,clock=lambda:T)
        self.assertEqual(collect(*args,fetch=f,clock=lambda:T)["status"],"duplicate")