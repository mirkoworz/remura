import gzip,hashlib,sqlite3,tempfile,unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from collectors import ctrader_archive_global_reader as g,ctrader_archive_period_catalog as c
from collectors import ctrader_depth_pack as d
from collectors.ctrader_depth_journal import SCHEMA

class TestGlobalReader(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        (self.root/"data").mkdir();self.folder=self.root/"packs";self.folder.mkdir()
        self.scratch=self.root/"scratch";self.scratch.mkdir()
        self.path=self.root/"data/ctrader-depth.sqlite"
        self.rows=[("s",i,i*d.DAY+1,'{"up":[],"gone":[]}') for i in range(1,37)]
        with sqlite3.connect(self.path) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","p","EURUSD",1,None,"recording",36,self.rows[-1][2],0))
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",self.rows)
    def tearDown(self):
        self.temp.cleanup()
    def period(self,lo,hi,name):
        return c.build_period(self.root,"depth",self.folder/(name+".sqlite"),lo*d.DAY,hi*d.DAY,floor=0)
    def catalog(self,periods):
        return c.decode_manifest(c.encode_manifest("depth",periods))
    def three(self):
        return self.catalog([self.period(0,12,"a"),self.period(12,24,"b"),self.period(24,37,"c")])
    def test_many_physical_periods_cross_session_late(self):
        ps=[self.period(i,i+1,"p"+str(i)) for i in range(37)]
        cat=self.catalog(ps);full=list(self.rows)
        late=("s",37,36*d.DAY+2,'{"up":[],"gone":[]}');tail=("s",38,38*d.DAY+1,'{"up":[],"gone":[]}')
        full.extend([late,tail])
        with sqlite3.connect(self.path) as db:
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",[late,tail])
            db.execute("UPDATE sessions SET events=38,last_received_us=?",(tail[2],))
            # Actual cold-only identities (not merely duplicates).
            db.execute("DELETE FROM events WHERE seq<=36 AND seq%2=0")
        with g.open_archive(self.root,self.folder,cat,"depth",self.scratch,fanin=4,floor=0) as (rows,stats,_):
            self.assertEqual(list(rows),full)
            self.assertTrue(stats["global_complete"]);self.assertEqual(stats["cold_only"],18)
            self.assertEqual(stats["replicas"],18);self.assertEqual(stats["hot_pre_cutoff_unpacked"],1)
            self.assertLessEqual(stats["max_pack_fanin"],4);self.assertLessEqual(stats["max_run_fanin"],4)
            self.assertGreater(stats["runs_written"],9)
        self.assertEqual(list(self.scratch.iterdir()),[])
    def test_stress_49_physical_packs(self):
        rows=[("s",(day-1)*512+i,day*d.DAY+i,'{"up":[],"gone":[]}') for day in range(1,49) for i in range(1,513)]
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM events")
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",rows)
            db.execute("UPDATE sessions SET events=?,last_received_us=?",(len(rows),rows[-1][2]))
        cat=self.catalog([self.period(i,i+1,"stress"+str(i)) for i in range(49)])
        result=g.verify(self.root,self.folder,cat,"depth",self.scratch,fanin=4,floor=0)
        h=hashlib.sha256()
        for row in rows:h.update(d.canon(row))
        self.assertEqual((result["rows"],result["sha256"]),(24576,h.hexdigest()))
        self.assertTrue(result["global_complete"]);self.assertEqual(result["selected_packs"],49)
        self.assertEqual(result["max_pack_fanin"],4);self.assertEqual(result["max_run_fanin"],4)
        self.assertGreater(result["runs_written"],13)
        print("STRESS49", result)
    def test_range_boundary_scope_and_global(self):
        cat=self.three();start,end=12*d.DAY,13*d.DAY
        a=g.query(self.root,self.folder,cat,"depth",self.scratch,start,end,limit=1,floor=0)
        b=g.query(self.root,self.folder,cat,"depth",self.scratch,start,end,scope="global",limit=1,floor=0,fanin=2)
        self.assertEqual(a["returned_rows"],[self.rows[11]])
        self.assertEqual(a["range_sha256"],b["range_sha256"]);self.assertFalse(a["global_complete"])
        self.assertTrue(a["audit_complete"]);self.assertTrue(b["global_complete"])
        self.assertEqual(a["selected_packs"],1);self.assertEqual(b["selected_packs"],3)
        self.assertIn("hot_pre_cutoff_unmatched_in_scope",a);self.assertNotIn("hot_pre_cutoff_unpacked",a)
    def test_range_truncation_still_drains(self):
        cat=self.three();q=g.query(self.root,self.folder,cat,"depth",self.scratch,0,37*d.DAY,scope="global",limit=2,floor=0,fanin=2)
        self.assertEqual(q["range_rows"],36);self.assertEqual(len(q["returned_rows"]),2)
        self.assertTrue(q["truncated"]);self.assertTrue(q["global_complete"])
    def test_omitted_corrupt_pack_not_global_certified(self):
        cat=self.three()
        with (self.folder/"c.sqlite").open("ab") as f:f.write(b"x")
        out=g.query(self.root,self.folder,cat,"depth",self.scratch,0,12*d.DAY,floor=0)
        self.assertFalse(out["global_complete"]);self.assertEqual(out["range_rows"],11)
        with self.assertRaisesRegex(ValueError,"SHA/size"):
            g.query(self.root,self.folder,cat,"depth",self.scratch,0,12*d.DAY,scope="global",floor=0)
    def test_duplicate_identity_cross_runs(self):
        # Same identity placed in two independent periods, metadata advanced
        # consistently, caught only by global merge (not by range-only audit).
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM events WHERE seq<>1")
            db.execute("UPDATE sessions SET events=1,last_received_us=?",(d.DAY+1,))
        a=self.period(0,2,"a");b=self.period(2,3,"empty")
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE events SET received_us=? WHERE seq=1",(3*d.DAY+1,))
            db.execute("UPDATE sessions SET last_received_us=?",(3*d.DAY+1,))
        cc=self.period(3,4,"c");cat=self.catalog([a,b,cc])
        # A global audit must fail even though only the last range is queried.
        with self.assertRaises(ValueError):
            g.query(self.root,self.folder,cat,"depth",self.scratch,3*d.DAY,4*d.DAY,scope="global",fanin=2,floor=0)
        self.assertEqual(list(self.scratch.iterdir()),[])
    def test_scratch_cap_and_cleanup(self):
        cat=self.three()
        with self.assertRaisesRegex(ValueError,"scratch byte cap"):
            with g.open_archive(self.root,self.folder,cat,"depth",self.scratch,fanin=2,cap=32,floor=0) as (rows,_,__):list(rows)
        self.assertEqual(list(self.scratch.iterdir()),[])
    def test_incomplete_stream_not_certified(self):
        cat=self.three()
        with g.open_archive(self.root,self.folder,cat,"depth",self.scratch,fanin=2,floor=0) as (rows,stats,_):
            next(rows);self.assertFalse(stats["audit_complete"]);self.assertFalse(stats["global_complete"])
        self.assertEqual(list(self.scratch.iterdir()),[])
    def test_run_digest_enforced(self):
        budget=g.Scratch(self.scratch,1024*1024,0)
        run=g.write_run(budget,self.rows,d)
        invalid=replace(run,sha="0"*64)
        with ExitStack() as stack:
            with self.assertRaisesRegex(ValueError,"scratch stream digest"):list(g.merge_runs(stack,[invalid],d))
        budget.remove(run);self.assertEqual(budget.used,0)
    def test_empty_range_after_archive(self):
        cat=self.three()
        q=g.query(self.root,self.folder,cat,"depth",self.scratch,37*d.DAY,38*d.DAY,floor=0)
        self.assertEqual(q["range_rows"],0);self.assertEqual(q["selected_packs"],0)
        self.assertFalse(q["global_complete"])

if __name__=="__main__":unittest.main()
