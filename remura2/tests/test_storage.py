import unittest, tempfile, sqlite3
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from engine.storage import Store
T="2026-12-15T12:00:00Z"
A="2026-12-15T12:01:00Z"
R="2026-12-15T12:02:00Z"
class TestStorage(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.s=Store(Path(self.tmp.name)/"test.sqlite")
        self.s.init()
    def tearDown(self): self.tmp.cleanup()
    def add(self, payload={"close":1}, **kw):
        return self.s.observe("synthetic","TEST","bars",T,A,R,payload,**kw)
    def test_insert(self): self.assertTrue(self.add())
    def test_duplicate(self):
        self.add(); self.assertFalse(self.add())
    def test_conflict(self):
        self.add()
        with self.assertRaises(ValueError): self.add({"close":2})
    def test_revision(self):
        self.add(); self.assertTrue(self.add({"close":2},revision=1))
    def test_no_lookahead(self):
        self.add()
        self.assertEqual(self.s.as_of("synthetic","bars",A),[])
        self.assertEqual(len(self.s.as_of("synthetic","bars",R)),1)
    def test_synthetic_separation(self):
        self.add(); self.assertEqual(self.s.as_of("synthetic","bars",R,synthetic=False),[])
    def test_invalid_time(self):
        with self.assertRaises(ValueError): self.s.observe("s","x","y",R,A,T,{})
    def test_quota(self):
        self.assertEqual(self.s.reserve("lab","a",2,3,now=T),"granted")
        self.assertEqual(self.s.reserve("lab","a",2,3,now=T),"duplicate")
        self.assertEqual(self.s.reserve("lab","b",2,3,now=T),"denied")
        self.assertEqual(self.s.reserve("lab","c",1,3,now=T),"granted")
    def test_concurrent(self):
        with ThreadPoolExecutor(max_workers=8) as ex:
            results=list(ex.map(lambda i:self.s.reserve("lab",str(i),1,5,now=T),range(20)))
        self.assertEqual(results.count("granted"),5)
        self.assertEqual(results.count("denied"),15)
    def test_daily_reset(self):
        self.s.reserve("lab","a",1,1,now=T)
        self.assertEqual(self.s.reserve("lab","a",1,1,now="2026-12-16T00:00:00Z"),"granted")
    def test_cap_change(self):
        self.s.reserve("lab","a",1,2,now=T)
        with self.assertRaises(ValueError): self.s.reserve("lab","b",1,3,now=T)
    def test_backup(self):
        self.add(); self.s.reserve("lab","a",1,2,now=T)
        p=Path(self.tmp.name)/"backup.sqlite"
        self.s.backup(p)
        with sqlite3.connect(p) as c:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(c.execute("SELECT count(*) FROM observations").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT used FROM budgets").fetchone()[0],1)
    def test_idempotent_init(self):
        self.add(); self.s.init(); self.assertEqual(len(self.s.as_of("synthetic","bars",R)),1)
if __name__=="__main__": unittest.main()
