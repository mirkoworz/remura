import copy, sqlite3, tempfile, unittest
from pathlib import Path
from collectors import ctrader_rotation_readiness as a
from collectors.ctrader_depth_journal import SCHEMA

def pair():
    start=1_000_000_000
    process={"ActiveState":"active","SubState":"running","MainPID":"123","NRestarts":"0"}
    x={"version":a.VERSION,"started_us":start-100,"at_us":start,"process":process,
       "process_stable":True,"resources_ok":True,"roles":{}}
    for role, expected in a.EXPECTED.items():
        x["roles"][role]={"files":{"db":{"device":1,"inode":2}},"markets":{
            source+":"+instrument:{"sessions":1,"committed":100,"last_receipt":start-1000,
             "state":"recording" if role=="depth" else "streaming","tail_consistent":True}
            for source,instrument in expected}}
    y=copy.deepcopy(x)
    y["started_us"]=start+a.MIN_INTERVAL_US
    y["at_us"]=y["started_us"]+100
    for role in y["roles"].values():
        for v in role["markets"].values():
            v.update(committed=110,last_receipt=y["at_us"]-10)
    return x,y

class ReadinessTest(unittest.TestCase):
    def test_activity_never_authorizes_cutover(self):
        x,y=pair()
        q=a.evaluate(x,y)
        self.assertTrue(q["market_activity_observed"])
        self.assertFalse(q["cutover_authorized"])
        self.assertEqual(len(q["markets"]),9)
    def test_weekend_no_growth(self):
        x,y=pair()
        y["roles"]=copy.deepcopy(x["roles"])
        q=a.evaluate(x,y)
        self.assertFalse(q["market_activity_observed"])
        self.assertEqual(len(q["flags"]),9)
    def test_one_missing_market(self):
        x,y=pair()
        y["roles"]["extra"]["markets"][a.extra.SOURCE+":XAUUSD"]["committed"]=100
        self.assertFalse(a.evaluate(x,y)["market_activity_observed"])
    def test_restart_and_inode(self):
        x,y=pair()
        y["process"]["NRestarts"]="1"
        y["roles"]["main"]["files"]["db"]["inode"]=3
        q=a.evaluate(x,y)
        self.assertIn("collector_changed_or_not_running",q["flags"])
        self.assertIn("main:database_replaced",q["flags"])
    def test_stale_future_or_bad_tail(self):
        for kind in ("stale","future","tail","regression"):
            x,y=pair()
            v=y["roles"]["depth"]["markets"]["ctrader_fp_depth:EURUSD"]
            if kind=="stale":v["last_receipt"]=x["at_us"]-1
            if kind=="future":v["last_receipt"]=y["at_us"]+1
            if kind=="tail":v["tail_consistent"]=False
            if kind=="regression":v["committed"]=99
            with self.subTest(kind=kind):
                self.assertFalse(a.evaluate(x,y)["market_activity_observed"])
    def test_resources_and_interval(self):
        x,y=pair()
        y["resources_ok"]=False
        y["started_us"]=x["at_us"]+1
        q=a.evaluate(x,y)
        self.assertIn("resource_review",q["flags"])
        self.assertIn("observation_interval",q["flags"])
    def test_readonly_real_sqlite_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"data").mkdir()
            path=root/"data/ctrader-depth.sqlite"
            with sqlite3.connect(path) as db:
                db.executescript(SCHEMA)
                db.executemany("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",[
                    ("s","ctrader_fp_depth","EURUSD",1,None,"recording",1,5,0),
                    ("synthetic","ctrader_fp_depth","EURUSD",2,None,"recording",0,None,1)])
                db.execute("INSERT INTO events VALUES (?,?,?,?)",("s",1,5,'{"up":[],"gone":[]}'))
            before=path.read_bytes()
            q=a.role_snapshot(root,"depth")["markets"]["ctrader_fp_depth:EURUSD"]
            self.assertEqual((q["sessions"],q["committed"],q["last_receipt"],q["tail_consistent"]),(1,1,5,True))
            self.assertEqual(path.read_bytes(),before)
            with sqlite3.connect(path) as db: db.execute("UPDATE sessions SET events=2 WHERE id='s'")
            self.assertFalse(a.role_snapshot(root,"depth")["markets"]["ctrader_fp_depth:EURUSD"]["tail_consistent"])
if __name__=="__main__":
    unittest.main()
