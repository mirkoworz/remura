import tempfile,unittest,sqlite3
from pathlib import Path
from engine.ctrader_market_health import sample,growth,VERSION,HOUR
from collectors.ctrader_live import SCHEMA
T=1797590000000000
class MarketHealth(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.p=Path(self.t.name)/"db"
        with sqlite3.connect(self.p) as c:
            c.executescript(SCHEMA)
            c.execute("INSERT INTO ctrader_sessions VALUES (?,?,?,?,?,?,?,?)",("s","src","GBPUSD",T-400000000,T-399000000,None,"streaming",3))
            c.executemany("INSERT INTO ctrader_ticks VALUES (?,?,?,?,?,?,?,?,?,?)",[("s",1,T-2000000,None,None,"plausible_ms",1,None,None,0),("s",2,T-1000000,None,None,"plausible_ms",None,2,None,0),("s",3,T-500000,None,None,"missing",4,3,None,0)])
    def test_sample(self):
        x=sample(self.p,"src",["GBPUSD","USDJPY"],T)
        self.assertEqual(x["GBPUSD"]["sample_count"],3)
        self.assertEqual(x["GBPUSD"]["committed_total"],3)
        self.assertEqual(x["GBPUSD"]["crossed_quotes"],1)
        self.assertEqual(x["GBPUSD"]["timestamp_not_plausible"],1)
        self.assertEqual(x["USDJPY"]["state"],"no_session")
    def test_stale(self):
        x=sample(self.p,"src",["GBPUSD"],T+400000000)["GBPUSD"]
        self.assertIn("event_freshness_review",x["flags"])
    def test_growth(self):
        prev={"version":VERSION,"hourly_samples":[{"at_us":T-HOUR,"db_bytes":100}]}
        s,g=growth(T,200,prev);self.assertEqual(g["bytes_per_day_linear"],2400)
        self.assertEqual(len(s),2)
    def test_initial(self):
        self.assertIsNone(growth(T,100,None)[1])
