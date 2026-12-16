import unittest,tempfile,sqlite3,json
from pathlib import Path
from engine.ctrader_depth_health import sample,distribution,report,VERSION
class DepthHealth(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name);(self.root/"data").mkdir();(self.root/"private").mkdir()
        self.now=2_000_000_000
        self.d=self.root/"data/ctrader-depth.sqlite";self.s=self.root/"data/remura.sqlite"
        with sqlite3.connect(self.d) as c:
            c.executescript("CREATE TABLE sessions(id,started_us,state,events,last_received_us,synthetic,instrument,source); CREATE TABLE events(session,seq,received_us,changes);")
            c.execute("INSERT INTO sessions VALUES ('a',?,'recording',2,?,0,'EURUSD','ctrader_fp_depth')",(self.now-10_000_000,self.now-1_000_000))
            c.executemany("INSERT INTO events VALUES ('a',?,?,?)",[(1,self.now-8_000_000,'{"up":[],"gone":["1"]}'),(2,self.now-1_000_000,'{"up":[],"gone":[]}')])
        with sqlite3.connect(self.s) as c:
            c.executescript("CREATE TABLE ctrader_sessions(session,started_us,outcome,source,instrument); CREATE TABLE ctrader_ticks(session,seq,received_us,source_ms,timestamp_state,pre_ack);")
            c.execute("INSERT INTO ctrader_sessions VALUES ('s',?,'streaming','ctrader_fp_live','EURUSD')",(self.now-10_000_000,))
            c.execute("INSERT INTO ctrader_ticks VALUES ('s',1,?,?,'plausible_ms',0)",(self.now-1_000_000,(self.now-1_000_000)//1000-20))
    def test_depth(self):
        d=sample(self.d,True,self.now);self.assertEqual(d["count"],2);self.assertEqual(d["changes"],1);self.assertEqual(d["gaps_over_5s"],1);self.assertEqual(d["local_sequence_breaks"],0)
    def test_spot(self):
        self.assertEqual(sample(self.s,False,self.now)["receipt_minus_source_ms"]["p95"],20)
    def test_empty_distribution(self):self.assertIsNone(distribution([]))
    def test_synthetic_excluded(self):
        with sqlite3.connect(self.d) as c:c.execute("UPDATE sessions SET synthetic=1")
        self.assertEqual(sample(self.d,True,self.now)["state"],"no_session")
    def test_stale_status(self):
        (self.root/"private/ctrader-depth-status.json").write_text(json.dumps({"generated_us":self.now-31_000_000,"state":"active"}))
        self.assertFalse(report(self.root,self.now,None,{"ActiveState":"active","SubState":"running"})["status_fresh"])
    def test_growth(self):
        r=report(self.root,self.now,None,{});r2=report(self.root,self.now+1_000_000,r,{})
        self.assertEqual(r2["storage"]["previous_sample_change"]["bytes_change"],0);self.assertFalse(r2["snapshot_complete"])
