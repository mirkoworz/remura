import tempfile,unittest
from pathlib import Path
from collectors.ctrader_live import normalize,setup,flush,disk_guard,ProbeError
from engine.storage import Store
T=1797354000000000
def event(**p):return {"payloadType":2131,"payload":{"ctidTraderAccountId":1,"symbolId":9,**p}}
class TestLive(unittest.TestCase):
    def row(self,**p):return normalize(event(**p),1,9,T,1,"s")
    def test_partial(self):
        r=self.row(bid=123456,timestamp=T//1000)
        self.assertEqual(r[6:9],(123456,None,None))
        self.assertEqual(r[5],"plausible_ms")
    def test_spread(self):self.assertEqual(self.row(bid=123456,ask=123467)[8],11)
    def test_crossed_retained(self):self.assertIsNone(self.row(bid=123467,ask=123456)[8])
    def test_future(self):self.assertEqual(self.row(bid=1,timestamp=T//1000+3000)[5],"future")
    def test_unknown_unit(self):self.assertEqual(self.row(bid=1,timestamp=T//1000000)[5],"unverified_unit")
    def test_missing(self):self.assertEqual(self.row(bid=1)[5],"missing")
    def test_other_account(self):
        self.assertIsNone(normalize(event(bid=1),2,9,T,1,"s"))
    def test_pre_ack(self):self.assertEqual(normalize(event(bid=1),1,9,T,1,"s",True)[9],1)
    def test_same_timestamp_kept(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/"db");s.init();setup(s)
            with s.connect() as c:c.execute("INSERT INTO ctrader_sessions(session,source,instrument,started_us,outcome) VALUES ('s','fp','EURUSD',1,'streaming')")
            rows=[normalize(event(bid=1,timestamp=1234),1,9,T,i,"s") for i in (1,2)]
            flush(s,"s",rows)
            self.assertEqual(rows,[])
            with s.connect() as c:self.assertEqual(c.execute("select count(*) from ctrader_ticks").fetchone()[0],2)
    def test_disk_cap(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"db";p.write_bytes(b"123")
            with self.assertRaises(ProbeError):disk_guard(p,cap=3,floor=0)
