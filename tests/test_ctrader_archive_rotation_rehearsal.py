import hashlib,json,sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_archive_reader as r, ctrader_depth_pack as d
from collectors import ctrader_archive_rotation_rehearsal as rr
from collectors.ctrader_depth_journal import SCHEMA

class TestRotation(unittest.TestCase):
    def fixture(self,root,late=False):
        cutoff=d.DAY*2
        path=root/"data/ctrader-depth.sqlite"
        path.parent.mkdir()
        a=("s",1,cutoff-1,'{"up":[["1","bid",100,"500"]],"gone":[]}')
        b=("s",2,cutoff if not late else cutoff-1,'{"up":[],"gone":["1"]}')
        with sqlite3.connect(path) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","provider","EURUSD",1,None,"recording",2,b[2],0))
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",[a,b])
        pack=root/"pack.sqlite"
        with sqlite3.connect(pack) as db:
            db.executescript(d.SCHEMA)
            s=("s","provider","EURUSD",1,None,"recording",1,a[2],0)
            db.execute("INSERT INTO sessions VALUES (?,?)",("s",json.dumps(s)))
            db.execute("INSERT INTO blocks VALUES (?,?,?,?,?,?,?,?,?,?)",d.encode([a]))
            report={"events":1,"canonical_stream_sha256":hashlib.sha256(d.canon(a)).hexdigest(),"days":[[1,1]]}
            db.executemany("INSERT INTO metadata VALUES (?,?)",[(k,json.dumps(v)) for k,v in {"version":d.VERSION,"cutoff_received_us_exclusive":cutoff,"report":report}.items()])
        return path,pack
    def test_crossday_restore_and_rollback(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);path,pack=self.fixture(root);sha=r.sha_file(path)
            report=rr.copy_only_role(root,root/"sandbox","depth",pack,r.sha_file(pack))
            self.assertEqual((report["deleted_copy"],report["tail"],report["sessions"]),(1,1,1))
            self.assertTrue(report["physical_restore_exact"] and report["rollback_exact"] and report["depth_book_exact"])
            self.assertEqual(r.sha_file(path),sha)
    def test_late_closed_row_refused(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);path,pack=self.fixture(root,late=True);sha=r.sha_file(path)
            with self.assertRaisesRegex(ValueError,"closed coverage mismatch"):
                rr.copy_only_role(root,root/"sandbox","depth",pack,r.sha_file(pack))
            self.assertEqual(r.sha_file(path),sha)
    def test_bad_pack_refused(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);path,pack=self.fixture(root);sha=r.sha_file(path)
            with self.assertRaisesRegex(ValueError,"pack file digest"):
                rr.copy_only_role(root,root/"sandbox","depth",pack,"0"*64)
            self.assertEqual(r.sha_file(path),sha)
    def test_other_table_mutation_detected(self):
        with sqlite3.connect(":memory:") as a,sqlite3.connect(":memory:") as b:
            for db in (a,b):db.execute("CREATE TABLE other(id INTEGER PRIMARY KEY, value TEXT)")
            a.execute("INSERT INTO other VALUES (1,'a')")
            b.execute("INSERT INTO other VALUES (1,'b')")
            with self.assertRaisesRegex(ValueError,"non-rotated table changed"):
                rr.other_tables(a,b,"events")
    def test_existing_destination_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);path,pack=self.fixture(root)
            dest=root/"s/original/data/ctrader-depth.sqlite";dest.parent.mkdir(parents=True);dest.touch()
            with self.assertRaisesRegex(ValueError,"not a fresh copy"):
                rr.copy_only_role(root,root/"s","depth",pack,r.sha_file(pack))
