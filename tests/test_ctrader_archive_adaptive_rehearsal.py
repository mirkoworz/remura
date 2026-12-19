import sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_archive_adaptive_rehearsal as a,ctrader_archive_wal_rehearsal as w,ctrader_archive_multipack as m,ctrader_depth_pack as d
from collectors.ctrader_depth_journal import SCHEMA
class TestAdaptive(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/"data").mkdir()
        self.db=self.root/"data/ctrader-depth.sqlite";self.cut=d.DAY*2
        self.rows=[("s",i,self.cut-600+i,'{"up":[],"gone":[]}') for i in range(1,401)]
        with sqlite3.connect(self.db) as c:
            c.executescript(SCHEMA)
            c.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","provider","EURUSD",1,None,"recording",400,self.rows[-1][2],0))
            c.executemany("INSERT INTO events VALUES (?,?,?,?)",self.rows)
        self.pack=self.root/"pack.sqlite";self.sha=m.build_window(self.root,"depth",self.pack,0,self.cut,floor=0)["sha256"];w.init(self.db)
    def tearDown(self):self.temp.cleanup()
    def physical(self):
        with sqlite3.connect(self.db) as c:return c.execute("SELECT * FROM events ORDER BY session,seq").fetchall()
    def test_policy_bounds(self):
        p=a.Policy()
        for _ in range(30):p.feedback(100,True)
        self.assertEqual(p.n,p.minimum);self.assertLessEqual(p.pause,24)
        for _ in range(100):p.feedback(0)
        self.assertEqual(p.n,p.maximum);self.assertEqual(p.pause,p.pause_min)
    def test_full_rotation_restore(self):
        w.publish(self.db,self.pack,self.sha)
        x=a.adaptive_batches(self.db,"depth",self.pack,self.sha);self.assertEqual(x["changed"],400);self.assertEqual(self.physical(),[])
        y=a.adaptive_batches(self.db,"depth",self.pack,self.sha,restore=True);self.assertEqual(y["changed"],400);self.assertEqual(self.physical(),self.rows)
    def test_precommit_rollback(self):
        w.publish(self.db,self.pack,self.sha)
        with self.assertRaises(w.Injected):a.adaptive_batches(self.db,"depth",self.pack,self.sha,fault="before")
        self.assertEqual(self.physical(),self.rows)
    def test_postcommit_resume(self):
        w.publish(self.db,self.pack,self.sha)
        with self.assertRaises(w.Injected):a.adaptive_batches(self.db,"depth",self.pack,self.sha,fault="after")
        self.assertLess(len(self.physical()),400)
        a.adaptive_batches(self.db,"depth",self.pack,self.sha)
        self.assertEqual(self.physical(),[])
        with self.assertRaises(w.Injected):a.adaptive_batches(self.db,"depth",self.pack,self.sha,restore=True,fault="after")
        a.adaptive_batches(self.db,"depth",self.pack,self.sha,restore=True)
        self.assertEqual(self.physical(),self.rows)
    def test_conflict_detected(self):
        w.publish(self.db,self.pack,self.sha)
        with sqlite3.connect(self.db) as c:c.execute("UPDATE events SET changes=? WHERE seq=1",('{"up":[],"gone":["1"]}',))
        with self.assertRaisesRegex(ValueError,"identity conflict"):a.adaptive_batches(self.db,"depth",self.pack,self.sha)
        self.assertEqual(len(self.physical()),400)
