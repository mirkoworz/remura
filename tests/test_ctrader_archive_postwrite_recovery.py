import shutil,sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_archive_postwrite_recovery as a
from collectors import ctrader_archive_crash_compaction as cc
from collectors import ctrader_archive_period_catalog as c
from collectors import ctrader_archive_reader as r
from collectors import ctrader_depth_pack as d
from collectors.ctrader_depth_journal import SCHEMA

class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.parent=Path(self.temp.name)
        self.sb=a.Sandbox(self.parent,"depth")
        self.old=self.sb.local("native.sqlite")
        self.post=self.sb.local("post.sqlite")
        self.rows=[("s",1,d.DAY-1,'{"up":[],"gone":[]}'),("s",2,d.DAY+1,'{"up":[],"gone":[]}')]
        with sqlite3.connect(self.old) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","ctrader_fp_depth","EURUSD",1,None,"recording",2,d.DAY+1,0))
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",self.rows)
        shutil.copyfile(self.old,self.sb.current)
        self.packs=self.parent/"packs";self.packs.mkdir()
        p=c.build_period(self.sb.folder/"fixed","depth",self.packs/"p.sqlite",0,d.DAY,floor=0)
        self.cat=c.decode_manifest(c.encode_manifest("depth",[p]))
        compact=self.sb.local("compact.sqlite")
        shutil.copyfile(self.old,compact)
        with sqlite3.connect(compact) as db:db.execute("DELETE FROM events WHERE seq=1")
        self.sb.publish(compact,cc.file_ref(self.sb.current))
        self.new=a.simulated_writes(self.sb.current,"depth",d.DAY)
        shutil.copyfile(self.sb.current,self.post)
    def tearDown(self):
        self.sb.temp.cleanup();self.temp.cleanup()
    def recover(self):
        return a.reconcile(self.sb,self.packs,self.cat,self.old,self.post,floor=0)
    def test_postwrite_recovery_full_reference(self):
        ref=self.sb.local("reference.sqlite")
        shutil.copyfile(self.old,ref)
        a.simulated_writes(ref,"depth",d.DAY)
        oldhash=r.sha_file(self.old);posthash=r.sha_file(self.post)
        candidate,q=self.recover()
        self.assertEqual((q["prefix_rows"],q["new_rows"],q["rehydrated_rows"],q["new_sessions"]),(2,3,1,2))
        cc.same_db(ref,candidate)
        self.sb.publish(candidate,cc.file_ref(self.sb.current))
        cc.same_db(ref,self.sb.current)
        self.assertEqual((r.sha_file(self.old),r.sha_file(self.post)),(oldhash,posthash))
    def test_old_identity_conflict(self):
        with sqlite3.connect(self.old) as db:db.execute("UPDATE events SET changes=? WHERE seq=1",('{"up":[],"gone":["1"]}',))
        current=cc.file_ref(self.sb.current)
        with self.assertRaisesRegex(ValueError,"old identity conflict"): self.recover()
        cc.verify_ref(self.sb.current,current)
    def test_counter_regression(self):
        with sqlite3.connect(self.post) as db:db.execute("UPDATE sessions SET events=1 WHERE id='s'")
        with self.assertRaisesRegex(ValueError,"progression"):self.recover()
    def test_mutated_pack_rejected(self):
        with (self.packs/"p.sqlite").open("ab") as f:f.write(b"x")
        with self.assertRaises(ValueError):self.recover()
    def test_switch_wrong_digest_and_sidecars(self):
        candidate,q=self.recover()
        ref=cc.file_ref(self.sb.current)
        with self.assertRaises(ValueError):self.sb.publish(candidate,{"sha":"0"*64,"bytes":ref["bytes"]})
        cc.verify_ref(self.sb.current,ref)
        side=Path(str(self.sb.current)+"-wal");side.touch()
        with self.assertRaisesRegex(ValueError,"sidecar"):self.sb.publish(candidate,ref)
        side.unlink()
        cc.verify_ref(self.sb.current,ref)
    def test_reject_outside_and_main(self):
        with self.assertRaisesRegex(ValueError,"role deferred"):a.Sandbox(self.parent,"main")
        with self.assertRaisesRegex(ValueError,"outside sandbox"):self.sb.publish(self.packs/"p.sqlite",cc.file_ref(self.sb.current))
        with self.assertRaisesRegex(ValueError,"snapshot outside"):a.reconcile(self.sb,self.packs,self.cat,self.packs/"p.sqlite",self.post,floor=0)
if __name__=="__main__":unittest.main()
