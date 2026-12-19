import sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_archive_wal_rehearsal as w,ctrader_archive_multipack as m,ctrader_archive_reader as r,ctrader_depth_pack as d
from collectors.ctrader_depth_journal import SCHEMA
class TestWALRehearsal(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/"data").mkdir()
        self.db=self.root/"data/ctrader-depth.sqlite";self.cut=d.DAY*2
        self.row=("s",1,self.cut-1,'{"up":[],"gone":[]}')
        with sqlite3.connect(self.db) as c:
            c.executescript(SCHEMA)
            c.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","provider","EURUSD",1,None,"recording",1,self.row[2],0))
            c.execute("INSERT INTO events VALUES (?,?,?,?)",self.row)
        self.pack=self.root/"pack.sqlite";self.sha=m.build_window(self.root,"depth",self.pack,0,self.cut,floor=0)["sha256"]
        w.init(self.db)
    def tearDown(self):self.temp.cleanup()
    def physical(self):
        with r.ro(self.db) as c:return list(c.execute("SELECT * FROM events"))
    def test_pointer_precommit(self):
        with self.assertRaises(w.Injected):w.publish(self.db,self.pack,self.sha,True)
        self.assertEqual(w.pointer(self.db),(None,None));self.assertEqual(self.physical(),[self.row])
    def test_delete_rollback_and_resume(self):
        w.publish(self.db,self.pack,self.sha)
        with self.assertRaises(w.Injected):w.change_batches(self.db,"depth",self.pack,self.sha,fault="before")
        self.assertEqual(self.physical(),[self.row])
        with self.assertRaises(w.Injected):w.change_batches(self.db,"depth",self.pack,self.sha,fault="after")
        self.assertEqual(self.physical(),[])
        self.assertEqual(w.change_batches(self.db,"depth",self.pack,self.sha)["changed"],0)
        with w.snapshot(self.db,"depth") as (_,rows,active):self.assertTrue(active);self.assertEqual(list(rows),[self.row])
    def test_reader_snapshot_and_restore(self):
        w.publish(self.db,self.pack,self.sha)
        with w.snapshot(self.db,"depth") as (_,rows,active):
            w.change_batches(self.db,"depth",self.pack,self.sha)
            self.assertEqual(list(rows),[self.row])
        with self.assertRaises(w.Injected):w.change_batches(self.db,"depth",self.pack,self.sha,restore=True,fault="after")
        self.assertEqual(self.physical(),[self.row])
        self.assertEqual(w.change_batches(self.db,"depth",self.pack,self.sha,restore=True)["changed"],0)
    def test_conflict_refused(self):
        w.publish(self.db,self.pack,self.sha)
        with sqlite3.connect(self.db) as c:c.execute("UPDATE events SET changes=? WHERE seq=1",('{"up":[],"gone":["1"]}',))
        with self.assertRaisesRegex(ValueError,"identity conflict"):w.change_batches(self.db,"depth",self.pack,self.sha)
        self.assertEqual(len(self.physical()),1)
    def test_no_pointer_refused(self):
        with self.assertRaisesRegex(ValueError,"pointer mismatch"):w.change_batches(self.db,"depth",self.pack,self.sha)
        self.assertEqual(self.physical(),[self.row])
