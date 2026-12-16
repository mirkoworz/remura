import unittest, tempfile, sqlite3
from pathlib import Path
from engine.ctrader_health import snapshot,assess,write_atomic,quota_view,GIB
class Health(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"test.sqlite";self.now=1797396600000000
        with sqlite3.connect(self.db) as c:
            c.executescript("""CREATE TABLE ctrader_sessions(session,source,instrument,started_us,subscribed_us,outcome);
            CREATE TABLE ctrader_ticks(session,seq,received_us,bid_1e5,ask_1e5,timestamp_state,pre_ack);
            CREATE TABLE budgets(provider,day,used,cap);""")
            c.execute("INSERT INTO ctrader_sessions VALUES ('s','ctrader_fp_live','EURUSD',1,2,'streaming')")
    def insert(self,seq,age,bid,ask,state="plausible_ms",pre=0):
        with sqlite3.connect(self.db) as c:c.execute("INSERT INTO ctrader_ticks VALUES ('s',?,?,?,?,?,?)",(seq,self.now-age*1000000,bid,ask,state,pre))
    def report(self):return snapshot(self.db,self.now)
    def flags(self,d,size=1,free=20*GIB,proc=None):return assess(d,proc or {"ActiveState":"active","SubState":"running"},size,free)
    def test_partial(self):
        self.insert(1,80,1,None);self.insert(2,2,None,2)
        d=self.report();self.assertEqual(d["age_seconds"],{"event":2,"bid":80,"ask":2})
        self.assertIn("bid_freshness_review",self.flags(d));self.assertEqual(d["receive_gaps_over_60s"],1)
    def test_pre_ack_and_future_excluded(self):
        self.insert(1,1,1,2,pre=1);self.insert(2,-1,1,2)
        self.assertEqual(self.report()["events_in_sample"],0)
    def test_fresh(self):
        self.insert(1,2,1,2);self.assertEqual(self.flags(self.report()),[])
    def test_timestamp(self):
        self.insert(1,2,1,2,"missing");self.assertIn("timestamp_review",self.flags(self.report()))
    def test_storage(self):
        self.assertIn("storage_headroom_review",self.flags(self.report(),size=4*GIB))
        self.assertIn("storage_headroom_review",self.flags(self.report(),free=11*GIB))
    def test_process(self):
        self.assertIn("collector_not_running",self.flags(self.report(),proc={"ActiveState":"failed"}))
    def test_old_session_excluded(self):
        self.insert(1,1,1,2)
        with sqlite3.connect(self.db) as c:c.execute("INSERT INTO ctrader_sessions VALUES ('new','ctrader_fp_live','EURUSD',3,4,'streaming')")
        self.assertIsNone(self.report()["age_seconds"]["event"])
    def test_quota(self):
        with sqlite3.connect(self.db) as c:c.execute("INSERT INTO budgets VALUES ('ctrader_spot','2026-12-16',100,120)")
        self.assertIn("quota_headroom_review",self.flags(self.report()))
    def test_empty_ledger_uses_config(self):
        cfg={"live_providers":{"ctrader_spot":{"daily_units":120},"ctrader_auth":{"daily_units":12}}}
        self.assertEqual(quota_view({},cfg)["ctrader_spot"],{"used":0,"cap":120})
        self.assertEqual(quota_view({"ctrader_spot":{"used":5,"cap":120}},cfg)["ctrader_spot"]["used"],5)
    def test_atomic(self):
        p=self.db.parent/"health.json";write_atomic(p,{"a":1});write_atomic(p,{"a":2})
        self.assertEqual(p.stat().st_mode&0o777,0o600);self.assertIn("2",p.read_text())
