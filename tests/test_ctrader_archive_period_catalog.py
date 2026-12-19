import json, sqlite3, tempfile, unittest
from pathlib import Path
from collectors import ctrader_archive_period_catalog as c, ctrader_archive_multipack as m
from collectors import ctrader_depth_pack as d
from collectors.ctrader_depth_journal import SCHEMA

class TestPeriodCatalog(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name); (self.root/"data").mkdir()
        self.folder=self.root/"packs"; self.folder.mkdir()
        self.path=self.root/"data/ctrader-depth.sqlite"
        self.rows=[("s",i,i*d.DAY+1,'{"up":[],"gone":[]}') for i in range(1,19)]
        with sqlite3.connect(self.path) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","provider","EURUSD",1,None,"recording",18,self.rows[-1][2],0))
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",self.rows)
    def tearDown(self):
        self.temp.cleanup()
    def period(self,lo,hi,name):
        return c.build_period(self.root,"depth",self.folder/(name+".sqlite"),lo*d.DAY,hi*d.DAY,floor=0)
    def two(self):
        a,b=self.period(0,10,"a"),self.period(10,20,"b")
        raw=c.encode_manifest("depth",[a,b])
        return c.publish(self.folder/"v1.json",raw)
    def test_18_independent_periods_cross_session(self):
        ps=[self.period(i,i+1,"p"+str(i)) for i in range(19)]
        cat=c.publish(self.folder/"many.json",c.encode_manifest("depth",ps))
        self.assertGreater(len(cat.periods),m.MAX_PACKS)
        self.assertEqual(cat.select(5*d.DAY,6*d.DAY),(ps[5],))
        self.assertEqual(cat.select(19*d.DAY,20*d.DAY),())
        out=c.verify(self.root,self.folder,cat,"depth",tail_only=True)
        self.assertEqual(out["rows"],18);self.assertEqual(out["cold_only"],18)
        with c.open_full(self.root,self.folder,cat,"depth") as (rows,_,stats):
            self.assertEqual(d.replay(rows),d.replay(self.rows))
        self.assertEqual(stats["replicas"],18)
    def test_late_hot_retained(self):
        cat=self.two()
        row=("s",19,19*d.DAY+1,'{"up":[],"gone":[]}')
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO events VALUES (?,?,?,?)",row)
            db.execute("UPDATE sessions SET events=?,last_received_us=? WHERE id='s'",(19,row[2]))
        out=c.verify(self.root,self.folder,cat,"depth")
        self.assertEqual(out["rows"],19);self.assertEqual(out["hot_pre_cutoff_unpacked"],1)
        with self.assertRaises(ValueError):c.verify(self.root,self.folder,cat,"depth",tail_only=True)
    def test_manifest_replace_and_pin(self):
        cat=self.two()
        candidate=self.period(0,10,"a2")
        raw=c.replaced(self.folder,cat,0,candidate)
        new=c.publish(self.folder/"v2.json",raw)
        self.assertEqual(new.generation,2);self.assertEqual(new.previous,cat.sha256)
        self.assertEqual(new.periods[1],cat.periods[1])
        self.assertEqual(c.load(self.folder/"v1.json",cat.sha256),cat)
        self.assertEqual(c.verify(self.root,self.folder,new,"depth")["sha256"],c.verify(self.root,self.folder,cat,"depth")["sha256"])
        with self.assertRaises(FileExistsError):c.publish(self.folder/"v1.json",raw)
        with self.assertRaises(ValueError):c.load(self.folder/"v1.json",new.sha256)
    def test_append_keeps_pinned_manifest(self):
        a=self.period(0,10,"a")
        cat=c.publish(self.folder/"v1.json",c.encode_manifest("depth",[a]))
        b=self.period(10,20,"b")
        new=c.publish(self.folder/"v2.json",c.appended(self.folder,cat,b))
        self.assertEqual(new.periods[0],cat.periods[0])
        self.assertEqual(new.previous,cat.sha256)
        self.assertEqual(c.verify(self.root,self.folder,new,"depth")["rows"],18)
        with self.assertRaisesRegex(ValueError,"gap/overlap"):c.appended(self.folder,cat,self.period(11,20,"gap"))
    def test_duplicate_identity_across_independent_periods(self):
        a=self.period(0,10,"a")
        # A conflicting receipt moves one identity into another period.
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE events SET received_us=? WHERE session='s' AND seq=1",(11*d.DAY+1,))
        b=self.period(10,20,"b")
        cat=c.decode_manifest(c.encode_manifest("depth",[a,b]))
        with self.assertRaises(ValueError):c.verify(self.root,self.folder,cat,"depth")
    def test_bad_chain_anchor(self):
        cat=self.two(); p=self.folder/"wrong.sqlite"
        result=m.build_window(self.root,"depth",p,10*d.DAY,20*d.DAY,cat.periods[0].packs[0].sha256,floor=0)
        bad=c.Period(10*d.DAY,20*d.DAY,(c.describe(p),))
        raw=c.encode_manifest("depth",[cat.periods[0],bad])
        with self.assertRaisesRegex(ValueError,"independent period chain"):
            c.verify(self.root,self.folder,c.decode_manifest(raw),"depth")
    def test_bad_manifest_refs_and_digest(self):
        cat=self.two()
        data=json.loads((self.folder/"v1.json").read_bytes())
        data["periods"][1]["lower"]+=d.DAY
        with self.assertRaisesRegex(ValueError,"gap/overlap"):c.decode_manifest(c.canonical(data))
        data["periods"][1]["lower"]-=d.DAY
        data["periods"][0]["packs"][0]["name"]="../a.sqlite"
        with self.assertRaisesRegex(ValueError,"reference"):c.decode_manifest(c.canonical(data))
        with (self.folder/"a.sqlite").open("ab") as f:f.write(b"x")
        with self.assertRaisesRegex(ValueError,"SHA/size"):c.audit_period(self.folder,"depth",cat.periods[0])
    def test_changed_replacement_rejected(self):
        cat=self.two()
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE events SET changes=? WHERE session='s' AND seq=1",('{"up":[], "gone":[]}',))
        candidate=self.period(0,10,"a2")
        with self.assertRaisesRegex(ValueError,"period replacement"):c.replaced(self.folder,cat,0,candidate)
    def test_catalog_index_beyond_full_scan_cap(self):
        ps=[c.Period(i*d.DAY,(i+1)*d.DAY,(c.Ref("p"+str(i)+".sqlite",f"{i:064x}",1024),)) for i in range(400)]
        cat=c.decode_manifest(c.encode_manifest("depth",ps))
        self.assertEqual(cat.select(398*d.DAY,400*d.DAY),tuple(ps[-2:]))
        self.assertEqual(len(cat.periods),400)
        with self.assertRaisesRegex(ValueError,"fan-in cap"):
            with c.open_full(self.root,self.folder,cat,"depth"):pass

if __name__=="__main__":unittest.main()
