import json,shutil,sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_archive_period_consolidation as z,ctrader_archive_period_catalog as c
from collectors import ctrader_archive_multipack as m,ctrader_archive_reader as r,ctrader_depth_pack as d
from collectors import ctrader_archive_wal_rehearsal as w
from collectors.ctrader_depth_journal import SCHEMA

class TestPeriodConsolidation(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        (self.root/"data").mkdir();self.folder=self.root/"packs";self.folder.mkdir()
        self.base=self.root/"data/ctrader-depth.sqlite"
        self.rows=[("s",i,i*d.DAY+1,'{"up":[],"gone":[]}') for i in range(1,8)]
        with sqlite3.connect(self.base) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","provider","EURUSD",1,None,"recording",7,self.rows[-1][2],0))
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",self.rows)
        self.first=c.build_period(self.root,"depth",self.folder/"first.sqlite",0,3*d.DAY,floor=0)
        p,q=self.folder/"target-a.sqlite",self.folder/"target-b.sqlite"
        m.build_window(self.root,"depth",p,3*d.DAY,4*d.DAY,c.anchor("depth",3*d.DAY),floor=0)
        x=c.describe(p);m.build_window(self.root,"depth",q,4*d.DAY,5*d.DAY,x.sha256,floor=0)
        self.target=c.Period(3*d.DAY,5*d.DAY,(x,c.describe(q)))
        self.last=c.build_period(self.root,"depth",self.folder/"last.sqlite",5*d.DAY,8*d.DAY,floor=0)
        self.cat=c.publish(self.folder/"v1.json",c.encode_manifest("depth",[self.first,self.target,self.last]))
        self.before=z.ManifestRef("v1.json",self.cat.sha256)
    def tearDown(self):self.temp.cleanup()
    def merged(self):
        p=self.folder/"merged.sqlite"
        raw,report=z.consolidate_period(self.folder,self.cat,1,p,floor=0)
        cat=c.publish(self.folder/"v2.json",raw)
        return p,cat,z.ManifestRef("v2.json",cat.sha256),report
    def test_exact_middle_period_anchor_provenance(self):
        p,cat,after,report=self.merged()
        self.assertEqual(cat.periods[0],self.first);self.assertEqual(cat.periods[2],self.last)
        self.assertEqual(report["source_history"],2);self.assertEqual(report["source_session_snapshots"],2)
        with r.ro(p) as db:
            meta,lo,hi,parent=m.pack_meta(db,"depth")
            self.assertEqual((lo,hi,parent),(3*d.DAY,5*d.DAY,c.anchor("depth",3*d.DAY)))
            self.assertEqual(list(d.unpack(db)),self.rows[2:4])
        z.transition(self.folder,self.before,after,1)
        self.assertEqual(c.verify(self.root,self.folder,cat,"depth")["rows"],7)
    def test_provenance_changed_rejected(self):
        p,cat,after,_=self.merged()
        with sqlite3.connect(p) as db:db.execute("UPDATE consolidation_sessions SET original='forged'")
        ps=list(cat.periods);ps[1]=c.Period(self.target.lower,self.target.upper,(c.describe(p),))
        bad=c.publish(self.folder/"bad.json",c.encode_manifest("depth",ps,self.cat))
        with self.assertRaisesRegex(ValueError,"replacement provenance"):z.transition(self.folder,self.before,z.ManifestRef("bad.json",bad.sha256),1)
    def test_successor_change_rejected(self):
        _,cat,after,_=self.merged()
        other=c.build_period(self.root,"depth",self.folder/"last-new.sqlite",5*d.DAY,8*d.DAY,floor=0)
        ps=list(cat.periods);ps[2]=other
        bad=c.publish(self.folder/"bad.json",c.encode_manifest("depth",ps,self.cat))
        with self.assertRaisesRegex(ValueError,"other periods changed"):z.transition(self.folder,self.before,z.ManifestRef("bad.json",bad.sha256),1)
    def test_pinned_switch_rollback_and_stale(self):
        _,cat,after,_=self.merged();proof=z.transition(self.folder,self.before,after,1)
        working=self.root/"working.sqlite";shutil.copyfile(self.base,working);z.init(working,self.folder,self.before)
        with sqlite3.connect(working) as db:db.execute("DELETE FROM events WHERE received_us>=? AND received_us<?",(3*d.DAY,5*d.DAY))
        s1=z.read_state(working)
        with z.snapshot(working,self.folder,"depth") as pinned:
            with self.assertRaises(w.Injected):z.switch(working,self.folder,s1,proof,fault="before")
            self.assertEqual(z.read_state(working),s1)
            with self.assertRaises(w.Injected):z.switch(working,self.folder,s1,proof,fault="after")
            self.assertEqual(z.read_state(working),(2,after))
            with self.assertRaisesRegex(ValueError,"stale"):z.switch(working,self.folder,s1,proof)
            self.assertEqual(z.verify_pinned(pinned,self.base,"depth",8*d.DAY)["cold_only"],2)
        s2=z.read_state(working)
        with z.snapshot(working,self.folder,"depth") as pinned:
            with self.assertRaises(w.Injected):z.switch(working,self.folder,s2,proof,rollback=True,fault="before")
            self.assertEqual(z.read_state(working),s2)
            with self.assertRaises(w.Injected):z.switch(working,self.folder,s2,proof,rollback=True,fault="after")
            self.assertEqual(z.verify_pinned(pinned,self.base,"depth",8*d.DAY)["catalog_generation"],2)
        self.assertEqual(z.read_state(working),(3,self.before))
        with z.snapshot(working,self.folder,"depth") as pinned:self.assertEqual(z.verify_pinned(pinned,self.base,"depth",8*d.DAY)["rows"],7)
    def test_changed_pack_after_proof_refused(self):
        p,_,after,_=self.merged();proof=z.transition(self.folder,self.before,after,1)
        working=self.root/"working.sqlite";shutil.copyfile(self.base,working);z.init(working,self.folder,self.before)
        expected=z.read_state(working)
        with p.open("ab") as f:f.write(b"x")
        with self.assertRaisesRegex(ValueError,"SHA/size"):z.switch(working,self.folder,expected,proof)
        self.assertEqual(z.read_state(working),expected)
    def test_recursive_provenance(self):
        p,cat,after,_=self.merged()
        # Build a larger independent period with the already consolidated pack
        # followed by an adjacent member of the same (not global) chain.
        q=self.folder/"continuation.sqlite"
        m.build_window(self.root,"depth",q,5*d.DAY,6*d.DAY,c.describe(p).sha256,floor=0)
        old=c.Period(3*d.DAY,6*d.DAY,(c.describe(p),c.describe(q)))
        tail=c.build_period(self.root,"depth",self.folder/"tail.sqlite",6*d.DAY,8*d.DAY,floor=0)
        parent=c.publish(self.folder/"rec-old.json",c.encode_manifest("depth",[self.first,old,tail]))
        raw,rep=z.consolidate_period(self.folder,parent,1,self.folder/"recursive.sqlite",floor=0)
        child=c.publish(self.folder/"rec-new.json",raw)
        self.assertEqual(rep["source_history"],4)
        z.transition(self.folder,z.ManifestRef("rec-old.json",parent.sha256),z.ManifestRef("rec-new.json",child.sha256),1)

if __name__=="__main__":unittest.main()
