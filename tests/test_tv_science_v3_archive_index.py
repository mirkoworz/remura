"""Isolated test fixtures for global archive metadata union."""
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_archive_index as i
from test_tradingview_science_v3 import fixture,raw,T

class IndexTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.db=self.root/"live.sqlite"
        self.out=self.root/"parts"
        self.a=v.Archive(self.db,synthetic=False,floor=0)
        self.day="2026-12-17"
        self.lo,self.hi=p.bounds(self.day)
        self.a.accept(raw(fixture()),self.lo)

    def export(self,day=None):
        return p.export_day(self.db,self.out,day or self.day,today=date(2026,12,19),floor=0)

    def test_overlap_and_query(self):
        self.export()
        with i.index(self.db,self.out,floor=0) as (c,info):
            r=i.report(c,info)
            self.assertEqual((r["unique_packets"],r["duplicate_replica_rows"]),(1,1))
            q=i.query(c,symbol="FX:EURUSD",start_ms=T-1,end_ms=T+1)
            self.assertEqual(len(q["rows"]),1)
            self.assertEqual(q["rows"][0]["source"],"live")
            self.assertFalse(q["truncated"])
            self.assertEqual(i.query(c,symbol="FX:EURUSD",start_ms=T-1,end_ms=T)["rows"],[])

    def test_cold_only_and_conflict_across_sources(self):
        self.export()
        other=self.root/"new.sqlite"
        a=v.Archive(other,synthetic=False,floor=0)
        x=fixture();x["configuration"]["lookback"]=31
        a.accept(raw(x),self.hi)
        with i.index(other,self.out,floor=0) as (c,info):
            r=i.report(c,info)
            self.assertEqual(r["unique_packets"],2)
            self.assertEqual(r["conflicting_events"],1)
            self.assertEqual(r["markets"][0]["cold_only"],1)
            self.assertEqual(r["markets"][0]["conflicting_packets"],2)
            q=i.query(c,symbol="FX:EURUSD",start_ms=T-1,end_ms=T+1,limit=1)
            self.assertTrue(q["truncated"])

    def test_revision_overlap_and_later_flag(self):
        self.export()
        x=fixture();x["configuration"]["lookback"]=31
        self.a.accept(raw(x),self.hi)
        self.export()
        self.export("2026-12-18")
        with i.index(self.db,self.out,floor=0) as (c,info):
            r=i.report(c,info)
            self.assertEqual((r["input_rows"],r["unique_packets"],r["conflicting_events"]),(5,2,1))

    def test_immutable_metadata_mismatch(self):
        self.export()
        with closing(self.a.connect()) as c,c:
            c.execute("UPDATE packets SET received_us=received_us+1")
        with self.assertRaisesRegex(ValueError,"immutable"):
            with i.index(self.db,self.out,floor=0): pass

    def test_tamper_and_bound(self):
        folder=Path(self.export()["partition"])
        with patch.object(i,"MAX_INPUT_ROWS",1):
            with self.assertRaisesRegex(ValueError,"budget"):
                with i.index(self.db,self.out,floor=0): pass
        with (folder/"packets.sqlite").open("ab") as f:f.write(b"x")
        with self.assertRaisesRegex(ValueError,"hash"):
            with i.index(self.db,self.out,floor=0): pass

    def test_unknown_directory_and_invalid_query(self):
        self.export()
        (self.out/"unknown").mkdir()
        with self.assertRaisesRegex(ValueError,"unexpected"):
            with i.index(self.db,self.out,floor=0): pass
        (self.out/"unknown").rmdir()
        with i.index(self.db,self.out,floor=0) as (c,info):
            with self.assertRaises(ValueError):
                i.query(c,symbol="FX:EURUSD",start_ms=T,end_ms=T)
            with self.assertRaises(ValueError):
                i.query(c,symbol="FX:EURUSD",start_ms=T-1,end_ms=T+1,limit=1001)
