import sqlite3,unittest
from collectors import ctrader_consumer_compatibility as a
from collectors.ctrader_depth_journal import SCHEMA as DEPTH
from collectors.ctrader_live import SCHEMA as SPOT
from collectors.ctrader_multisymbol import SOURCE

class CompatibilityTest(unittest.TestCase):
    def test_depth_prefix_and_window_hidden(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript(DEPTH)
            cutoff=10*a.HOUR
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","ctrader_fp_depth","EURUSD",a.HOUR,None,"recording",3,cutoff+1,0))
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",[("s",1,a.HOUR+1,'{}'),("s",2,cutoff-1,'{}'),("s",3,cutoff+1,'{}')])
            v=a.compare(db,"depth",cutoff,cutoff+10)
            self.assertEqual((v["physical_rows"],v["hypothetical_cold_rows"],v["hypothetical_hot_rows"]),(3,2,1))
            self.assertEqual(v["historical_window"]["microstructure_rows_hidden"],1)
            self.assertEqual(v["historical_window"]["depth_prefix_hidden"],2)
    def test_closed_count_mismatch(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript(DEPTH);cutoff=10*a.HOUR
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","ctrader_fp_depth","EURUSD",a.HOUR,cutoff-1,"closed",1,cutoff-2,0))
            db.execute("INSERT INTO events VALUES (?,?,?,?)",("s",1,cutoff-2,'{}'))
            self.assertEqual(a.compare(db,"depth",cutoff,cutoff)["historical_window"]["would_trigger_count_mismatch"],1)
    def test_extra_counts_and_recent(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript(SPOT);cutoff=10*a.HOUR
            db.execute("INSERT INTO ctrader_sessions VALUES (?,?,?,?,?,?,?,?)",("s",SOURCE,"XAUUSD",1,2,None,"streaming",3))
            db.executemany("INSERT INTO ctrader_ticks VALUES (?,?,?,?,?,?,?,?,?,?)",[("s",i,t,None,None,"missing",100,None,None,pre) for i,t,pre in [(1,cutoff-10,0),(2,cutoff-1,1),(3,cutoff+1,0)]])
            x=a.compare(db,"extra",cutoff,cutoff+100)["markets"]["XAUUSD"]
            self.assertEqual((x["logical_count_unchanged"],x["latest_hot_rows"],x["recent_nonpreack_rows"],x["recent_removed"]),(3,1,2,1))
    def test_invalid(self):
        with sqlite3.connect(":memory:") as db:
            with self.assertRaises(ValueError):a.compare(db,"main",1,2)
            with self.assertRaises(ValueError):a.compare(db,"extra",3,2)
if __name__=="__main__":unittest.main()
