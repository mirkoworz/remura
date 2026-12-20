import hashlib, sqlite3, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from collectors import ctrader_archive_consumer as a, ctrader_archive_period_catalog as c
from collectors import ctrader_depth_pack as d
from collectors.ctrader_depth_journal import SCHEMA

class ConsumerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "data").mkdir()
        self.folder = self.root / "packs"
        self.folder.mkdir()
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        self.hot = self.root / "data/ctrader-depth.sqlite"
        self.rows = [("a",1,d.DAY-1,'{"up":[],"gone":[]}'),
                     ("a",2,d.DAY+1,'{"up":[],"gone":[]}'),
                     ("b",1,d.DAY+2,'{"up":[],"gone":[]}')]
        with sqlite3.connect(self.hot) as db:
            db.executescript(SCHEMA)
            db.executemany("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)", [
                ("a","source1","EURUSD",1,None,"recording",2,d.DAY+1,0),
                ("b","source2","GBPUSD",1,None,"recording",1,d.DAY+2,0)])
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",self.rows)
        periods = [c.build_period(self.root,"depth",self.folder/f"p{i}.sqlite",i*d.DAY,(i+1)*d.DAY,floor=0) for i in range(2)]
        self.cat = c.decode_manifest(c.encode_manifest("depth",periods))
        with sqlite3.connect(self.hot) as db:
            db.execute("DELETE FROM events WHERE session='a' AND seq=1")
    def tearDown(self):
        self.temp.cleanup()
    def query(self, **kw):
        req = a.Request("depth",0,2*d.DAY,**kw)
        return a.query(self.root,self.folder,self.cat,self.scratch,req,floor=0)
    def test_exact_filtered_cold_and_hot(self):
        q = self.query(scope="global",source="source1",instrument="EURUSD",limit=1)
        self.assertEqual(q["matched_rows"],2)
        self.assertEqual(q["native_sha256"],hashlib.sha256(b"".join(d.canon(x) for x in self.rows[:2])).hexdigest())
        self.assertEqual(q["sample"][0],dict(zip(("session","seq","received_us","changes"),self.rows[0]),source="source1",instrument="EURUSD",session_started_us=1))
        self.assertTrue(q["truncated"])
        self.assertTrue(q["audit"]["global_complete"])
        self.assertEqual(q["audit"]["cold_only"],1)
        self.assertEqual((q["first_received_us"],q["last_received_us"]),(d.DAY-1,d.DAY+1))
    def test_range_exclusive_and_scope(self):
        q = a.query(self.root,self.folder,self.cat,self.scratch,a.Request("depth",d.DAY-1,d.DAY),floor=0)
        self.assertEqual(q["matched_rows"],1)
        self.assertEqual(q["audit"]["selected_packs"],1)
        self.assertTrue(q["audit"]["audit_complete"])
        self.assertFalse(q["audit"]["global_complete"])
    def test_empty_filter_and_zero_sample(self):
        q = self.query(source="absent")
        self.assertEqual((q["matched_rows"],q["sample"],q["first_received_us"],q["last_received_us"],q["truncated"]),(0,[],None,None,False))
        self.assertEqual(q["native_sha256"],hashlib.sha256(b"").hexdigest())
        q = self.query(limit=0)
        self.assertEqual((q["matched_rows"],q["sample"],q["truncated"]),(3,[],True))
    def test_byte_budget_still_drains(self):
        with patch.object(a,"MAX_SAMPLE_BYTES",2):
            q = self.query(scope="global")
        self.assertEqual((q["matched_rows"],q["sample_bytes"],q["sample_rows"]),(3,2,0))
        self.assertTrue(q["truncated"])
        self.assertTrue(q["audit"]["global_complete"])
    def test_corruption_after_sample_fails(self):
        with (self.folder/"p1.sqlite").open("ab") as f: f.write(b"x")
        with self.assertRaises(ValueError): self.query(scope="global",limit=0,source="absent")
        self.assertEqual(list(self.scratch.iterdir()),[])
    def test_pinned_manifest(self):
        path = self.folder/"manifest.json"
        path.write_bytes(c.encode_manifest("depth",self.cat.periods))
        req = a.Request("depth",0,2*d.DAY)
        q = a.query_pinned(self.root,self.folder,path,self.cat.sha256,self.scratch,req,floor=0)
        self.assertEqual(q["audit"]["manifest_sha"],self.cat.sha256)
        with self.assertRaisesRegex(ValueError,"manifest SHA"):
            a.query_pinned(self.root,self.folder,path,"0"*64,self.scratch,req,floor=0)
    def test_bad_requests(self):
        for req in [a.Request("depth",True,2),a.Request("depth",0,0),a.Request("depth",0,2,limit=1001),a.Request("depth",0,2,scope="all"),a.Request("depth",0,2,source=" "),a.Request("main",0,2)]:
            with self.subTest(req=req),self.assertRaises(ValueError):
                a.query(self.root,self.folder,self.cat,self.scratch,req,floor=0)
    def test_spot_projection_preserves_nulls(self):
        from collectors import ctrader_spot_pack as spot
        row=("s",1,10,None,None,"missing",110000,None,None,1)
        out=a.project(row,("s","p","EURUSD",1,None,None,"open",1),spot.COLS.split(","))
        self.assertEqual((out["bid_1e5"],out["ask_1e5"],out["spread_1e5"],out["pre_ack"],out["source_ms"]),(110000,None,None,1,None))

if __name__ == "__main__":
    unittest.main()
