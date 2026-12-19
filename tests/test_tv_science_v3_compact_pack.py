"""Isolated tests of compact pack framing and integrity."""
from datetime import date
import hashlib
from pathlib import Path
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_compact_pack as k
from test_tradingview_science_v3 import fixture,raw

class PackTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.db=self.root/"source.sqlite"
        a=v.Archive(self.db,synthetic=False,floor=0)
        self.day="2026-12-17";lo,_=p.bounds(self.day)
        self.bodies=[raw(fixture("FX:EURUSD")),raw(fixture("FX:GBPUSD")),raw(fixture("FX:USDCHF"))]
        for j,b in enumerate(self.bodies):a.accept(b,lo+j)
        self.partition=Path(p.export_day(self.db,self.root/"parts",self.day,today=date(2026,12,19),floor=0)["partition"])
        self.pack=self.root/"compact"

    def test_roundtrip_multiblock_metadata(self):
        with patch.object(k,"MAX_RECORDS",2):
            r=k.from_partition(self.partition,self.pack)
        self.assertEqual(r["rows"],3)
        self.assertTrue(k.verify(self.pack)["verified"])
        with closing(p.opened(self.db)) as c:
            for row in c.execute(p.SELECT):
                m,b=k.get(self.pack,row[0])
                self.assertEqual(m,row[:13])
                self.assertEqual(b,v.restore(row[13],row[12],row[0]))

    def test_tamper_stream(self):
        k.from_partition(self.partition,self.pack)
        with (self.pack/"blocks.bin").open("r+b") as f:
            b=f.read(1);f.seek(0);f.write(bytes([b[0]^1]))
        with self.assertRaises(ValueError):k.verify(self.pack)
        with self.assertRaises((ValueError,k.zlib.error)):k.get(self.pack,hashlib.sha256(self.bodies[0]).hexdigest())

    def test_tamper_index(self):
        k.from_partition(self.partition,self.pack)
        with (self.pack/"index.sqlite").open("ab") as f:f.write(b"x")
        with self.assertRaises(ValueError):k.verify(self.pack)

    def test_no_overwrite_and_missing_digest(self):
        k.from_partition(self.partition,self.pack)
        with self.assertRaises(FileExistsError):k.from_partition(self.partition,self.pack)
        with self.assertRaises(KeyError):k.get(self.pack,"00"*32)

    def test_wrong_day_and_reversed_order_no_publish(self):
        with closing(p.opened(self.db)) as c:
            rows=c.execute(p.SELECT+" ORDER BY sha256 DESC").fetchall()
        with self.assertRaises(ValueError):k.build(rows,self.pack,self.day)
        self.assertFalse(self.pack.exists())
        with self.assertRaises(ValueError):k.build(rows[::-1],self.pack,"2026-12-18")
        self.assertFalse(self.pack.exists())

    def test_metadata_tamper_rejected(self):
        with closing(p.opened(self.db)) as c:
            rows=c.execute(p.SELECT+" ORDER BY sha256").fetchall()
        r=list(rows[0]);r[2]="FX:OTHER";rows[0]=tuple(r)
        with self.assertRaises(ValueError):k.build(rows,self.pack,self.day)
        self.assertFalse(self.pack.exists())
