from datetime import date
import tempfile,unittest
from pathlib import Path
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_rotation_budget as b
from engine import tv_science_v3_partitions as p
from test_tradingview_science_v3 import fixture,raw

class BudgetTest(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"source.sqlite"
        self.today=date(2026,12,20)
        a=v.Archive(self.path,synthetic=False,floor=0)
        self.day="2026-12-19";self.body=raw(fixture())
        a.accept(self.body,p.bounds(self.day)[0]+1)
    def test_exact_scan_and_source_unchanged(self):
        before=p.file_hash(self.path)
        q=b.inspect(self.path,today=self.today,free_bytes=100*1024**3)
        self.assertEqual((q["utc_receipt_day"],q["rows"],q["closed_day_rows"],q["closed_day_raw_bytes"]),(self.day,1,1,len(self.body)))
        self.assertEqual(q["state"],"estimated_space_available")
        self.assertFalse(q["live_switch_authorized"])
        self.assertEqual(before,p.file_hash(self.path))
    def test_floor_boundary(self):
        q=b.inspect(self.path,today=self.today,free_bytes=0)
        need=q["floor_bytes"]+q["scratch_allowance_bytes"]
        self.assertIn("insufficient_estimated_headroom",b.inspect(self.path,today=self.today,free_bytes=need-1)["flags"])
        self.assertEqual(b.inspect(self.path,today=self.today,free_bytes=need)["state"],"estimated_space_available")
    def test_open_or_empty_day(self):
        with self.assertRaises(ValueError):b.inspect(self.path,self.today.isoformat(),today=self.today)
        self.assertIn("no_closed_day_rows",b.inspect(self.path,"2026-12-18",today=self.today)["flags"])
    def test_cap_pressure_does_not_authorize(self):
        q=b.budget(rows=2,raw_bytes=200,day_rows=1,day_raw_bytes=100,logical_bytes=80,physical_bytes=80,free_bytes=10**10,cap=100,floor=0)
        self.assertTrue(q["live_cap_pressure"]);self.assertFalse(q["live_switch_authorized"])
        self.assertEqual(q["live_cap_remaining_bytes"],20)
    def test_invalid_budget(self):
        with self.assertRaises(ValueError):
            b.budget(rows=1,raw_bytes=v.MAX_BODY+1,day_rows=1,day_raw_bytes=1,logical_bytes=1,physical_bytes=1,free_bytes=100)
if __name__=="__main__":unittest.main()
