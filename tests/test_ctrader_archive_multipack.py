import json,sqlite3,tempfile,unittest
from pathlib import Path
from collectors import ctrader_archive_multipack as m,ctrader_archive_reader as r,ctrader_depth_pack as d
from collectors.ctrader_depth_journal import SCHEMA
class TestMultipack(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        (self.root/"data").mkdir()
        self.hot=self.root/"data/ctrader-depth.sqlite"
        self.split=d.DAY*2;self.end=d.DAY*3
        self.a=("s",1,self.split-1,'{"up":[["1","bid",100,"500"]],"gone":[]}')
        self.b=("s",2,self.split+1,'{"up":[["2","ask",101,"600"]],"gone":[]}')
        with sqlite3.connect(self.hot) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",("s","provider","EURUSD",1,None,"recording",2,self.b[2],0))
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",[self.a,self.b])
        self.p=self.root/"a.sqlite";self.q=self.root/"b.sqlite"
        self.sha=m.build_window(self.root,"depth",self.p,0,self.split,floor=0)["sha256"]
        self.shb=m.build_window(self.root,"depth",self.q,self.split,self.end,self.sha,floor=0)["sha256"]
        self.refs=[(self.p,self.sha),(self.q,self.shb)]
    def tearDown(self):self.temp.cleanup()
    def stream(self,refs=None):
        with m.open_multipack(self.root,"depth",self.refs if refs is None else refs) as (ss,rows,hot,cutoff,stats):
            return list(rows),dict(stats)
    def test_full_replicas(self):
        rows,stats=self.stream()
        self.assertEqual(rows,[self.a,self.b]);self.assertEqual(stats["replicas"],2)
    def test_physical_tail_crossing_late_and_book(self):
        c=("s",3,self.split+2,'{"up":[],"gone":["1"]}')
        e=("s",4,self.end,'{"up":[],"gone":["2"]}')
        with sqlite3.connect(self.hot) as db:
            db.execute("DELETE FROM events")
            db.executemany("INSERT INTO events VALUES (?,?,?,?)",[c,e])
            db.execute("UPDATE sessions SET events=4,last_received_us=?",(self.end,))
        rows,stats=self.stream()
        expected=[self.a,self.b,c,e]
        self.assertEqual(rows,expected);self.assertEqual(d.replay(rows),d.replay(expected))
        self.assertEqual((stats["cold_only"],stats["hot_pre_cutoff_unpacked"],stats["hot_tail"]),(2,1,1))
    def test_reversed_missing_first(self):
        with self.assertRaisesRegex(ValueError,"chain gap"):
            self.stream(self.refs[::-1])
    def test_wrong_predecessor(self):
        with sqlite3.connect(self.q) as db:
            db.execute("UPDATE metadata SET value=? WHERE key='previous_pack_sha256'",(json.dumps("0"*64),))
        with self.assertRaisesRegex(ValueError,"predecessor"):
            self.stream([(self.p,self.sha),(self.q,r.sha_file(self.q))])
    def test_gap(self):
        with sqlite3.connect(self.q) as db:
            db.execute("UPDATE metadata SET value=? WHERE key='lower_bound_received_us_inclusive'",(json.dumps(self.split+d.DAY),))
            db.execute("UPDATE metadata SET value=? WHERE key='cutoff_received_us_exclusive'",(json.dumps(self.end+d.DAY),))
        with self.assertRaisesRegex(ValueError,"chain gap"):
            self.stream([(self.p,self.sha),(self.q,r.sha_file(self.q))])
    def test_corrupt_file(self):
        with self.assertRaisesRegex(ValueError,"digest"):
            self.stream([(self.p,self.sha),(self.q,"0"*64)])
    def test_hot_conflict(self):
        with sqlite3.connect(self.hot) as db:db.execute("UPDATE events SET changes=? WHERE seq=1",('{"up":[],"gone":[]}',))
        with self.assertRaisesRegex(ValueError,"identity conflict"):
            self.stream()
    def test_pack_session_regression(self):
        with sqlite3.connect(self.q) as db:
            s=json.loads(db.execute("SELECT original FROM sessions").fetchone()[0]);s[6]=1;s[7]=self.a[2]
            db.execute("UPDATE sessions SET original=?",(json.dumps(s),))
        with self.assertRaisesRegex(ValueError,"session progression"):
            self.stream([(self.p,self.sha),(self.q,r.sha_file(self.q))])
    def test_legacy_first(self):
        with sqlite3.connect(self.p) as db:db.execute("DELETE FROM metadata WHERE key in ('chain_version','previous_pack_sha256','lower_bound_received_us_inclusive')")
        sha=r.sha_file(self.p)
        with sqlite3.connect(self.q) as db:db.execute("UPDATE metadata SET value=? WHERE key='previous_pack_sha256'",(json.dumps(sha),))
        rows,_=self.stream([(self.p,sha),(self.q,r.sha_file(self.q))]);self.assertEqual(rows,[self.a,self.b])
    def test_no_overwrite_and_predecessor_required(self):
        with self.assertRaises(ValueError):m.build_window(self.root,"depth",self.p,0,self.split,floor=0)
        with self.assertRaisesRegex(ValueError,"predecessor"):
            m.build_window(self.root,"depth",self.root/"c.sqlite",self.split,self.end,floor=0)
    def test_lower_bound_enforced(self):
        with sqlite3.connect(self.q) as db:
            row=("s",2,self.split-1,self.b[3]);db.execute("DELETE FROM blocks")
            db.execute("INSERT INTO blocks VALUES (?,?,?,?,?,?,?,?,?,?)",d.encode([row]))
        with self.assertRaisesRegex(ValueError,"outside window"):
            self.stream([(self.p,self.sha),(self.q,r.sha_file(self.q))])
