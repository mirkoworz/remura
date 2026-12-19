import sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_archive_consolidation as c,ctrader_archive_multipack as m,ctrader_archive_reader as r,ctrader_archive_chain_rehearsal as chain,ctrader_archive_wal_rehearsal as w,ctrader_depth_pack as d
from collectors.ctrader_depth_journal import SCHEMA
class TestConsolidation(unittest.TestCase):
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
        self.refs=[self.x,self.y];self.out=self.root/"merged.sqlite"
    def tearDown(self):self.temp.cleanup()
    def merged(self):
        a=c.consolidate("depth",self.refs,self.out,floor=0)
        return (str(self.out),a["sha256"]),a
    def test_exact_and_provenance(self):
        new,report=self.merged()
        self.assertEqual(report["source_history"],2);self.assertEqual(report["source_session_snapshots"],2)
        with r.ro(self.out) as db:
            self.assertEqual(list(d.unpack(db)),self.rows)
            self.assertEqual(db.execute("SELECT count(*) FROM consolidation_sources").fetchone()[0],2)
        self.assertEqual(r.sha_file(Path(self.x[0])),self.x[1])
    def test_nested_lineage(self):
        new,_=self.merged();p=self.root/"third.sqlite"
        z=m.build_window(self.root,"depth",p,d.DAY*3,d.DAY*4,new[1],floor=0)
        res=c.consolidate("depth",[new,(str(p),z["sha256"])],self.root/"again.sqlite",floor=0)
        self.assertEqual(res["source_history"],4)
    def test_reversed_and_bad_sha(self):
        with self.assertRaisesRegex(ValueError,"chain gap"):c.consolidate("depth",self.refs[::-1],self.out,floor=0)
        with self.assertRaisesRegex(ValueError,"SHA"):c.consolidate("depth",[self.x,(self.y[0],"0"*64)],self.out,floor=0)
        self.assertFalse(self.out.exists())
    def test_replace_and_rollback(self):
        new,_=self.merged();chain.init(self.path)
        chain.append(self.path,"depth",(0,[]),self.x);one=chain.read_state(self.path)
        chain.mutate(self.path,"depth",one);chain.append(self.path,"depth",one,self.y);old=chain.read_state(self.path);chain.mutate(self.path,"depth",old)
        with chain.snapshot(self.path,"depth") as (_,stream,g,n):
            with self.assertRaises(w.Injected):c.replace_chain(self.path,"depth",old,new,fault="before")
            self.assertEqual(chain.read_state(self.path),old)
            with self.assertRaises(w.Injected):c.replace_chain(self.path,"depth",old,new,fault="after")
            self.assertEqual(list(stream),self.rows)
        active=chain.read_state(self.path);self.assertEqual(active,(3,[new]))
        with chain.snapshot(self.path,"depth") as (_,stream,_,n):self.assertEqual(list(stream),self.rows);self.assertEqual(n,1)
        c.rollback_pointer(self.path,active,old,new)
        self.assertEqual(chain.read_state(self.path),(4,self.refs))
    def test_plan_and_no_overwrite(self):
        self.assertEqual(c.plan(self.refs)["action"],"keep")
        self.assertEqual(c.plan(self.refs,threshold=2)["action"],"consolidate")
        self.merged()
        with self.assertRaisesRegex(ValueError,"destination"):c.consolidate("depth",self.refs,self.out,floor=0)
