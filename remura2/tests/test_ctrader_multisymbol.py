import tempfile,unittest
from pathlib import Path
from collectors.ctrader_multisymbol import Router,candidates,subscription,pilot_store
from engine.storage import Store
from collectors.ctrader_probe import ProbeError
T=1797526500000000
def event(sid,aid=7,**p):return {"payloadType":2131,"payload":{"ctidTraderAccountId":aid,"symbolId":sid,**p}}
def inv():
    return {"provider":"FP Trading LIVE","markets":[{"canonical":"XAUUSD","provider_symbol":"XAUUSD","symbol_id":12,"status":"exact_name_candidate"},{"canonical":"GBPUSD","provider_symbol":"GBPUSD","symbol_id":13,"status":"exact_name_candidate"}]}
class Multi(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.s=Store(Path(self.t.name)/"extra.sqlite")
    def router(self):return Router(self.s,7,{12:"XAUUSD",13:"GBPUSD"},9,T,floor=0)
    def test_exact_candidates(self):
        m=candidates(inv(),["XAUUSD","GBPUSD"]);self.assertEqual(m,{12:"XAUUSD",13:"GBPUSD"});self.assertEqual(subscription(7,m)["symbolId"],[12,13])
    def test_absent_or_ambiguous(self):
        for name in ("USDJPY","EURUSD","XAUUSD.a"):
            with self.assertRaises(ValueError):candidates(inv(),[name])
        p=inv();p["markets"].append(dict(p["markets"][0]))
        with self.assertRaises(ValueError):candidates(p,["XAUUSD"])
    def test_primary_overlap(self):
        with self.assertRaises(ValueError):Router(self.s,7,{9:"XAUUSD"},9,T,floor=0)
    def test_interleaving_and_partial(self):
        r=self.router()
        self.assertFalse(r.record(event(9,bid=100),T));self.assertFalse(r.record(event(12,aid=8,bid=100),T))
        self.assertTrue(r.record(event(12,bid=123,timestamp=T//1000),T,True))
        self.assertTrue(r.record(event(13,ask=456),T+1))
        self.assertTrue(r.record(event(12,bid=124,ask=126),T+2))
        self.assertEqual(r.flush(),3)
        with self.s.connect() as c:
            rows=c.execute("SELECT s.instrument,t.seq,t.bid_1e5,t.ask_1e5,t.pre_ack FROM ctrader_ticks t JOIN ctrader_sessions s USING(session) ORDER BY s.instrument,t.seq").fetchall()
            self.assertEqual(rows,[("GBPUSD",1,None,456,0),("XAUUSD",1,123,None,1),("XAUUSD",2,124,126,0)])
            self.assertEqual(c.execute("SELECT sum(ticks) FROM ctrader_sessions").fetchone()[0],3)
        r.close(T+3)
        with self.s.connect() as c:self.assertEqual(c.execute("SELECT count(*) FROM ctrader_sessions WHERE outcome='stopped'").fetchone()[0],2)
    def test_reconnect_preserves_prefix(self):
        r=self.router();r.record(event(12,bid=10),T);r.flush()
        n=self.router();n.record(event(12,bid=11),T+1);n.close(T+2)
        with self.s.connect() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM ctrader_ticks").fetchone()[0],2)
            self.assertEqual(c.execute("SELECT count(*) FROM ctrader_sessions WHERE outcome='interrupted' AND ended_us IS NULL").fetchone()[0],2)
    def test_cap(self):
        r=self.router();r.record(event(12,bid=10),T);r.cap=1
        with self.assertRaises(ProbeError):r.flush()
        self.assertEqual(len(r.batch),1)
        with self.s.connect() as c:self.assertEqual(c.execute("SELECT count(*) FROM ctrader_ticks").fetchone()[0],0)
    def test_path_separate(self):
        self.assertEqual(pilot_store(self.t.name).path.name,"ctrader-extra-live.sqlite")