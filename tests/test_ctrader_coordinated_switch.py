import shutil,sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_coordinated_switch as a
from collectors import ctrader_archive_crash_compaction as cc
from collectors import ctrader_archive_postwrite_recovery as p
from collectors import ctrader_archive_period_catalog as c
from collectors import ctrader_depth_pack as d
from collectors import ctrader_archive_reader as r
from collectors.ctrader_depth_journal import SCHEMA

class CoordinatedTest(unittest.TestCase):
    def config(self,stack):
        folder=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        sb=stack.enter_context(p.Sandbox(folder,"depth"))
        old=sb.local(a.OLD)
        with sqlite3.connect(old) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","ctrader_fp_depth","EURUSD",1,None,"recording",2,d.DAY+1,0))
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",[("s",1,d.DAY-1,'{"up":[],"gone":[]}'),("s",2,d.DAY+1,'{"up":[],"gone":[]}')])
        shutil.copyfile(old,sb.current)
        packs=folder/"packs";packs.mkdir()
        period=c.build_period(sb.folder/"fixed","depth",packs/"p.sqlite",0,d.DAY,floor=0)
        cat=a.initialize(sb,packs,c.encode_manifest("depth",[period]))
        new=sb.local(a.NEW)
        shutil.copyfile(old,new)
        with sqlite3.connect(new) as db:
            db.execute("DELETE FROM events WHERE seq=1")
        a.intent(sb,"activate",packs,cat,floor=0)
        return sb,packs,cat
    def activate(self,sb,packs,cat):
        q=a.recover(sb,packs)
        self.assertEqual(q["pointer"],a.cfg("catalog",2,cat.sha256))
        return q
    def append(self,sb,packs):
        ref=sb.local("reference.sqlite")
        shutil.copyfile(sb.local(a.OLD),ref);ref.chmod(0o600)
        p.simulated_writes(sb.current,"depth",d.DAY)
        p.simulated_writes(ref,"depth",d.DAY)
        current=cc.file_ref(sb.current)
        a.recover(sb,packs)
        cc.verify_ref(sb.current,current)
        return ref
    def test_activation_fault_boundaries(self):
        from contextlib import ExitStack
        for boundary in ("activate_catalog_rename","activate_stage_synced","activate_db_rename","activate_db_published","activate_done_link"):
            with self.subTest(boundary=boundary), ExitStack() as stack:
                sb,packs,cat=self.config(stack)
                self.assertEqual(a.kill_at(sb,packs,boundary)["exitcode"],-9)
                if boundary!="activate_done_link":
                    with self.assertRaisesRegex(ValueError,"pending"):a.consumer_config(sb,packs)
                q=self.activate(sb,packs,cat)
                self.assertEqual(a.recover(sb,packs),q)
                self.assertFalse(a.stage_path(sb).exists())
                with r.ro(sb.current) as db:self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],1)
    def test_restore_fault_boundaries_after_commits(self):
        from contextlib import ExitStack
        for boundary in ("restore_stage_synced","restore_db_rename","restore_db_published","restore_catalog_rename","restore_done_link"):
            with self.subTest(boundary=boundary), ExitStack() as stack:
                sb,packs,cat=self.config(stack)
                self.activate(sb,packs,cat);ref=self.append(sb,packs)
                evidence=a.intent(sb,"restore",packs,cat,floor=0)
                self.assertEqual(evidence["new_rows"],3)
                self.assertEqual(a.kill_at(sb,packs,boundary)["exitcode"],-9)
                if boundary!="restore_done_link":
                    with self.assertRaisesRegex(ValueError,"pending"):a.consumer_config(sb,packs)
                q=a.recover(sb,packs)
                self.assertEqual(q["pointer"],a.cfg("native",3))
                cc.same_db(ref,sb.current)
                self.assertEqual(a.recover(sb,packs),q)
                self.assertFalse(a.stage_path(sb).exists())
    def test_intent_only(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            sb,packs,cat=self.config(stack)
            with self.assertRaisesRegex(ValueError,"pending"):a.consumer_config(sb,packs)
            self.activate(sb,packs,cat)
            ref=self.append(sb,packs)
            a.intent(sb,"restore",packs,cat,floor=0)
            a.recover(sb,packs);cc.same_db(ref,sb.current)
    def test_unexpected_pending_commit_refused(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            sb,packs,cat=self.config(stack)
            p.simulated_writes(sb.current,"depth",d.DAY)
            current=cc.file_ref(sb.current)
            with self.assertRaisesRegex(ValueError,"unexpected pending state"):a.recover(sb,packs)
            cc.verify_ref(sb.current,current)
    def test_pack_corruption_refused(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            sb,packs,cat=self.config(stack)
            with (packs/"p.sqlite").open("ab") as f:f.write(b"x")
            current=cc.file_ref(sb.current)
            with self.assertRaises(ValueError):a.recover(sb,packs)
            cc.verify_ref(sb.current,current)
    def test_committed_inode_replacement_refused(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            sb,packs,cat=self.config(stack)
            self.activate(sb,packs,cat)
            replacement=sb.current.with_name("replacement.sqlite")
            shutil.copyfile(sb.current,replacement);replacement.replace(sb.current)
            with self.assertRaisesRegex(ValueError,"inode changed"):a.recover(sb,packs)
    def test_impossible_order_refused(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            sb,packs,cat=self.config(stack)
            sb.publish(sb.local(a.NEW),cc.file_ref(sb.current))
            with self.assertRaisesRegex(ValueError,"impossible activation order"):a.recover(sb,packs)
if __name__=="__main__":unittest.main()
