"""Isolated synthetic cache tests. No production database writes."""
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_archive_cache as k
from test_tradingview_science_v3 import fixture,raw,T

class CacheTests(unittest.TestCase):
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
        self.part=p.export_day(self.db,self.out,self.day,today=date(2026,12,19),floor=0)
        self.cache=self.root/k.CACHE_NAME

    def refresh(self,**kw):
        return k.refresh(self.db,self.out,floor=0,**kw)

    def test_initial_reuse_query_and_audit(self):
        a=self.refresh()
        self.assertEqual((a["unique_packets"],a["partitions_verified"],a["new_partition_rows"]),(1,1,1))
        q=dict(symbol="FX:EURUSD",start_ms=T-1,end_ms=T+1)
        b=self.refresh(query_args=q)
        self.assertEqual((b["rows_read"],b["partitions_reused"],b["new_partition_rows"]),(1,1,0))
        self.assertEqual(b["query"]["rows"][0]["source"],"live")
        c=self.refresh(full_audit=True)
        self.assertEqual((c["partitions_verified"],c["new_partition_rows"]),(1,0))

    def test_new_partition_conflict(self):
        self.refresh()
        x=fixture();x["configuration"]["lookback"]=31
        self.a.accept(raw(x),self.hi)
        p.export_day(self.db,self.out,"2026-12-18",today=date(2026,12,19),floor=0)
        b=self.refresh()
        self.assertEqual((b["partitions_verified"],b["partitions_reused"],b["new_partition_rows"]),(1,1,1))
        self.assertEqual((b["unique_packets"],b["conflicting_events"],b["duplicate_replica_rows"]),(2,1,2))
        self.assertEqual(b["markets"][0]["conflicting_packets"],2)

    def test_tamper_abort_and_rollback(self):
        a=self.refresh()
        self.a.accept(raw(fixture("FX:GBPUSD")),self.lo+1)
        path=Path(self.part["partition"])/"packets.sqlite"
        with path.open("ab") as f:f.write(b"x")
        with self.assertRaisesRegex(ValueError,"hash"):self.refresh()
        with closing(p.opened(self.cache)) as c:
            self.assertEqual(c.execute("select count(*) from packets").fetchone()[0],1)
            self.assertEqual(c.execute("select refreshed_utc from cache_state").fetchone()[0],a["refreshed_utc"])

    def test_missing_partition(self):
        self.refresh()
        folder=Path(self.part["partition"])
        folder.rename(self.root/"saved")
        with self.assertRaisesRegex(ValueError,"missing"):self.refresh()

    def test_missing_live(self):
        self.refresh()
        with closing(self.a.connect()) as c,c:c.execute("DELETE FROM packets")
        with self.assertRaisesRegex(ValueError,"disappeared"):self.refresh()

    def test_budget_and_binding(self):
        with patch.object(k,"MAX_REFRESH_ROWS",1):
            with self.assertRaisesRegex(ValueError,"budget"):self.refresh()
        self.assertEqual(self.refresh()["unique_packets"],1)
        other=self.root/"other.sqlite"
        v.Archive(other,synthetic=False,floor=0)
        with self.assertRaisesRegex(ValueError,"bound"):
            k.refresh(other,self.out,floor=0)

    def test_private_mode(self):
        self.refresh()
        self.cache.chmod(0o644)
        with self.assertRaises(PermissionError):self.refresh()

    def test_cold_only_conflict_after_initial_build(self):
        other=self.root/"other.sqlite"
        a=v.Archive(other,synthetic=False,floor=0)
        x=fixture();x["configuration"]["lookback"]=31
        a.accept(raw(x),self.hi)
        result=k.refresh(other,self.out,floor=0)
        self.assertEqual((result["unique_packets"],result["conflicting_events"]),(2,1))
        self.assertEqual(result["markets"][0]["cold_only"],1)
        self.assertEqual(result["markets"][0]["conflicting_packets"],2)
