import unittest,sqlite3,tempfile
from pathlib import Path
from collectors.ctrader_history import decode,signed,persist,SCHEMA
from engine.storage import Store
class History(unittest.TestCase):
    def payload(self,rows,more=False):return {"ctidTraderAccountId":"1","hasMore":more,"tickData":[{"timestamp":t,"tick":p} for t,p in rows]}
    def test_signed_cumulative(self):
        more,r=decode(self.payload([("1000","110000"),("-10","-2"),("0","3"),("-20","0")]),1,900,1000)
        self.assertFalse(more);self.assertEqual([(x[1],x[2]) for x in r],[(1000,110000),(990,109998),(990,110001),(970,110001)])
    def test_truncation(self):self.assertTrue(decode(self.payload([(1000,1)],True),1,900,1000)[0])
    def test_empty(self):self.assertEqual(decode(self.payload([]),1,900,1000),(False,[]))
    def test_empty_truncated(self):
        with self.assertRaises(ValueError):decode(self.payload([],True),1,900,1000)
    def test_outside(self):
        with self.assertRaises(ValueError):decode(self.payload([(1000,1),(-101,1)]),1,900,1000)
    def test_bad_order(self):
        with self.assertRaises(ValueError):decode(self.payload([(990,1),(1,1)]),1,900,1000)
    def test_bad_price(self):
        with self.assertRaises(ValueError):decode(self.payload([(990,1),(0,-1)]),1,900,1000)
    def test_bad_account(self):
        with self.assertRaises(ValueError):decode(self.payload([]),2,900,1000)
    def test_bad_type(self):
        for v in (True,1.2,"1e2","-"):
            with self.assertRaises(ValueError):signed(v)
    def test_atomic_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            s=Store(Path(td)/"test.sqlite")
            with s.connect() as c:c.executescript(SCHEMA)
            p=[("bid",2000,False,[(0,1000,110000,1000,110000)])]
            from unittest.mock import patch
            with patch("collectors.ctrader_history.disk_guard"):
                persist(s,p,900,1000)
                with self.assertRaises(sqlite3.IntegrityError):persist(s,p,900,1000)
            with s.connect() as c:self.assertEqual(c.execute("select count(*) from ctrader_history_ticks").fetchone()[0],1)
