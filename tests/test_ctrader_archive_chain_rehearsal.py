import sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_archive_chain_rehearsal as c,ctrader_archive_multipack as m,ctrader_archive_wal_rehearsal as w,ctrader_depth_pack as d
from collectors.ctrader_depth_journal import SCHEMA
class TestChain(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/"data").mkdir()
        self.path=self.root/"data/ctrader-depth.sqlite";s=d.DAY*2;e=d.DAY*3
        self.rows=[("s",1,s-1,'{"up":[],"gone":[]}'),("s",2,s+1,'{"up":[],"gone":[]}')]
        with sqlite3.connect(self.path) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","provider","EURUSD",1,None,"recording",2,s+1,0))
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",self.rows)
        p=self.root/"a.sqlite";q=self.root/"b.sqlite"
        self.x=(str(p),m.build_window(self.root,"depth",p,0,s,floor=0)["sha256"])
        self.y=(str(q),m.build_window(self.root,"depth",q,s,e,self.x[1],floor=0)["sha256"])
        c.init(self.path)
    def tearDown(self):self.temp.cleanup()
    def append_first(self):
        c.append(self.path,"depth",(0,[]),self.x);return c.read_state(self.path)
    def test_append_pre_post_commit(self):
        one=self.append_first()
        with self.assertRaises(w.Injected):c.append(self.path,"depth",one,self.y,fault="before")
        self.assertEqual(c.read_state(self.path),one)
        with self.assertRaises(w.Injected):c.append(self.path,"depth",one,self.y,fault="after")
        self.assertEqual(c.read_state(self.path),(2,[self.x,self.y]))
    def test_gap_and_stale(self):
        with self.assertRaisesRegex(ValueError,"chain gap"):c.append(self.path,"depth",(0,[]),self.y)
        self.append_first()
        with self.assertRaisesRegex(ValueError,"stale chain"):c.append(self.path,"depth",(0,[]),self.x)
    def test_reader_pins_generation(self):
        one=self.append_first();c.mutate(self.path,"depth",one)
        with c.snapshot(self.path,"depth") as (_,stream,g,packs):
            c.append(self.path,"depth",one,self.y);two=c.read_state(self.path);c.mutate(self.path,"depth",two)
            self.assertEqual((g,packs),(1,1));self.assertEqual(list(stream),self.rows)
        with c.snapshot(self.path,"depth") as (_,stream,g,packs):
            self.assertEqual((g,packs),(2,2));self.assertEqual(list(stream),self.rows)
    def test_restore_guard_and_rollback(self):
        one=self.append_first();c.mutate(self.path,"depth",one)
        with self.assertRaisesRegex(ValueError,"not fully restored"):c.pop_restored(self.path,"depth",one)
        c.mutate(self.path,"depth",one,restore=True)
        with self.assertRaises(w.Injected):c.pop_restored(self.path,"depth",one,fault="before")
        self.assertEqual(c.read_state(self.path),one)
        with self.assertRaises(w.Injected):c.pop_restored(self.path,"depth",one,fault="after")
        self.assertEqual(c.read_state(self.path),(2,[]))
    def test_stale_mutation_refused(self):
        one=self.append_first();c.append(self.path,"depth",one,self.y)
        with self.assertRaisesRegex(ValueError,"stale chain"):c.mutate(self.path,"depth",one)
    def test_new_pack_missing_hot_refused(self):
        one=self.append_first()
        with sqlite3.connect(self.path) as db:db.execute("DELETE FROM events WHERE seq=2")
        with self.assertRaisesRegex(ValueError,"not exact hot replica"):c.append(self.path,"depth",one,self.y)
