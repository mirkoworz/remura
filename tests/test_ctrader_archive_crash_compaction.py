import os,shutil,signal,sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_archive_crash_compaction as x

class TestCrashCompaction(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
        self.old=self.folder/x.OLD
        with sqlite3.connect(self.old) as db:
            db.executescript("CREATE TABLE payload(id INTEGER PRIMARY KEY,data BLOB); CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT) WITHOUT ROWID; PRAGMA user_version=7; PRAGMA application_id=1234;")
            db.executemany("INSERT INTO payload VALUES (?,?)",[(i,bytes([i%255])*2048) for i in range(2000)])
            db.execute("INSERT INTO metadata VALUES ('owner','test')")
            db.execute("DELETE FROM payload WHERE id<1950")
        self.before=x.file_ref(self.old)
    def tearDown(self):
        self.temp.cleanup()
    def test_real_kills_vacuum_link_switch_rollback(self):
        initial=x.initialize(self.folder)
        killed=x.kill_at(self.folder,"vacuum_running",floor=0,timeout=30)
        self.assertEqual(killed["exit_code"],-signal.SIGKILL)
        recover=x.recover(self.folder);self.assertEqual(recover["status"],"discarded_stage")
        self.assertEqual(recover["active"]["generation"],1);self.assertFalse((self.folder/x.STAGE).exists())
        self.assertEqual(x.kill_at(self.folder,"candidate_linked",floor=0,timeout=30)["exit_code"],-9)
        recover=x.recover(self.folder);self.assertEqual(recover["status"],"recovered_ready")
        self.assertEqual(recover["active"]["file"],x.OLD)
        self.assertEqual(x.kill_at(self.folder,"pointer_renamed",floor=0,timeout=30)["exit_code"],-9)
        active=x.recover(self.folder)["active"]
        self.assertEqual((active["file"],active["generation"]),(x.NEW,2))
        self.assertLess(active["ref"]["bytes"],initial["bytes"])
        x.same_db(self.old,self.folder/x.NEW)
        self.assertEqual(x.kill_at(self.folder,"rollback_renamed",floor=0,timeout=30)["exit_code"],-9)
        rolled=x.recover(self.folder)["active"]
        self.assertEqual(rolled,{"file":x.OLD,"generation":3,"ref":initial})
        self.assertTrue((self.folder/x.NEW).exists())
    def test_real_kill_after_ready_publication(self):
        x.initialize(self.folder)
        killed=x.kill_at(self.folder,"ready_published",floor=0,timeout=30)
        self.assertEqual(killed["exit_code"],-9)
        state=x.recover(self.folder)
        self.assertEqual(state["status"],"ready");self.assertEqual(state["active"]["file"],x.OLD)
        self.assertEqual(x.advance(self.folder,floor=0)["active"]["file"],x.NEW)
    def test_generation_corrupt_after_ready_fails_closed(self):
        x.initialize(self.folder)
        x.kill_at(self.folder,"ready_published",floor=0,timeout=30)
        x.recover(self.folder)
        path=self.folder/x.NEW;os.chmod(path,0o600)
        with path.open("ab") as f:f.write(b"x")
        with self.assertRaisesRegex(ValueError,"checksum"):x.advance(self.folder,floor=0)
        self.assertEqual(x.read_json(self.folder/x.ACTIVE)["file"],x.OLD)
        x.verify_ref(self.old,self.before)
    def test_exact_rowid_and_metadata_guard(self):
        other=self.folder/"other.sqlite";shutil.copyfile(self.old,other)
        with sqlite3.connect(other) as db:db.execute("UPDATE metadata SET value='changed'")
        with self.assertRaisesRegex(ValueError,"table changed"):x.same_db(self.old,other)
    def test_sidecar_guard(self):
        wal=Path(str(self.old)+"-wal");wal.write_bytes(b"fake")
        with self.assertRaisesRegex(ValueError,"sidecar"):x.initialize(self.folder)
        self.assertFalse((self.folder/x.ACTIVE).exists())
    def test_disk_floor_refusal(self):
        old=x.initialize(self.folder)
        with self.assertRaisesRegex(ValueError,"disk floor"):x.advance(self.folder,floor=shutil.disk_usage(self.folder).free+1)
        self.assertEqual(x.pointer(self.folder),{"generation":1,"file":x.OLD,"ref":old})
        self.assertFalse((self.folder/x.NEW).exists())
    def test_initial_plan_only_recovery(self):
        os.chmod(self.old,0o400)
        x.atomic_json(self.folder/x.PLAN,{"version":x.VERSION,"source":x.file_ref(self.old)})
        state=x.recover(self.folder)
        self.assertEqual(state["active"]["file"],x.OLD);self.assertEqual(state["active"]["generation"],1)
    def test_idempotent_resume_and_rollback(self):
        x.initialize(self.folder)
        a=x.advance(self.folder,floor=0)["active"]
        self.assertEqual(x.advance(self.folder,floor=0)["active"],a)
        b=x.rollback(self.folder)["active"]
        self.assertEqual(x.rollback(self.folder)["active"],b)
        self.assertEqual((a["generation"],b["generation"]),(2,3))
        self.assertTrue((self.folder/x.NEW).is_file())

if __name__=="__main__":unittest.main()
