"""Synthetic tests for copy-only partitions; no production writes."""
import hashlib
from datetime import date
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing

from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p
from test_tradingview_science_v3 import fixture, raw

class Partitions(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.db=self.root/"live.sqlite"
        self.out=self.root/"partitions"
        self.a=v.Archive(self.db,synthetic=False,floor=0)
        self.day="2026-12-17"
        self.lo,self.hi=p.bounds(self.day)
        self.body=raw(fixture())
        self.a.accept(self.body,self.lo)

    def export(self,day=None):
        return p.export_day(self.db,self.out,day or self.day,today=date(2026,12,19),floor=0)

    def test_exact_copy_and_idempotence(self):
        result=self.export()
        self.assertTrue(result["verified"] and result["published"] and result["matches_live_snapshot"])
        folder=Path(result["partition"])
        with closing(p.opened(folder/"packets.sqlite")) as c:
            r=c.execute(p.SELECT).fetchone()
            self.assertEqual(v.restore(r[13],r[12],r[0]),self.body)
            self.assertEqual(r[5],self.lo)
        self.assertFalse(self.export()["published"])
        self.assertEqual(len(list(self.out.iterdir())),1)
        with closing(p.opened(self.db)) as c:
            self.assertEqual(c.execute("select count(*) from packets").fetchone()[0],1)

    def test_late_conflict_preserves_revision(self):
        result=self.export()
        x=fixture()
        x["configuration"]["lookback"]=31
        self.a.accept(raw(x),self.hi)
        prev=p.verify_partition(result["partition"],source=self.db)
        self.assertFalse(prev["matches_live_snapshot"])
        updated=self.export()
        self.assertNotEqual(updated["partition"],result["partition"])
        self.assertTrue(updated["matches_live_snapshot"])
        second=self.export("2026-12-18")
        self.assertEqual(second["rows"],1)
        for folder in (updated["partition"],second["partition"]):
            with closing(p.opened(Path(folder)/"packets.sqlite")) as c:
                self.assertEqual(c.execute("select identity_conflict from packets").fetchone()[0],1)

    def test_late_receipt_same_day(self):
        old=self.export()
        self.a.accept(raw(fixture("FX:GBPUSD")),self.lo+1)
        self.assertFalse(p.verify_partition(old["partition"],source=self.db)["matches_live_snapshot"])
        self.assertEqual(self.export()["rows"],2)

    def test_tamper(self):
        result=self.export()
        f=Path(result["partition"])/"packets.sqlite"
        with f.open("ab") as stream: stream.write(b"tamper")
        with self.assertRaises(ValueError):p.verify_partition(result["partition"])
        with self.assertRaises(ValueError):self.export()

    def test_current_day_empty_and_synthetic(self):
        with self.assertRaises(ValueError):self.export("2026-12-19")
        self.assertEqual(self.export("2026-12-16")["rows"],0)
        synthetic=self.root/"synthetic.sqlite"
        v.Archive(synthetic,floor=0)
        with self.assertRaises(ValueError):
            p.export_day(synthetic,self.out,self.day,today=date(2026,12,19),floor=0)

    def test_corrupt_source(self):
        with closing(self.a.connect()) as c,c:
            c.execute("UPDATE packets SET compressed=?",(b"bad",))
        with self.assertRaises((ValueError,v.zlib.error)):
            self.export()
        self.assertEqual(list(self.out.iterdir()),[])

if __name__=="__main__":unittest.main()
