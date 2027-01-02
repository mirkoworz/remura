"""New synthetic scope/overlap verification. No HTTP, real DB, or quota writes."""
import sqlite3,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path("/srv/remura2")
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/"stage-r2-new-177"));sys.path.insert(0,str(ROOT/"stage-r2-new-178"))
import eia_weekly_public_178 as m
import batch_public_178 as b
from test_eia_weekly_public_177 import fixture,AT
def candidate(series,synthetic=False):
    raw=fixture(series)
    r=m.Receipt(m.SOURCES[series].url,AT,len(raw),m.sha(raw),"text/html",200,synthetic)
    return m.parse_candidate(series,raw,r,"2025-01-01","2025-01-31")
class ScopeTests(unittest.TestCase):
    def test_batch_exact_order(self):
        self.assertEqual(b.BATCH,("PET.WCSSTUS1.W","PET.WGTSTUS1.W","PET.WDISTUS1.W","NG.NW2_EPG0_SWO_R48_BCF.W"))
    def test_authorized_read_scope_all_four(self):
        for series in b.BATCH:
            with self.subTest(series=series):
                c=candidate(series);self.assertEqual(len(c.rows),5);self.assertFalse(c.receipt.synthetic)
    def test_outside_scope_denied_including_prior(self):
        for s in ("PET.WCESTUS1.W","PET.WCRFPUS2.W","NG.RNGWHHD.W"):
            with self.subTest(series=s),self.assertRaises(m.Reject):candidate(s)
    def test_real_memory_write_rejected(self):
        with sqlite3.connect(":memory:") as db:
            m.setup_memory(db)
            for s in b.BATCH:
                with self.assertRaises(m.Reject):m.stage_memory(db,candidate(s))
            self.assertEqual(db.execute("select count(*) from eia_captures").fetchone()[0],0)
    def test_distinct_ledger_ids(self):
        self.assertEqual(len({b.request_id(s) for s in b.BATCH}),4)
    def test_exact_numeric_and_null(self):
        p={"a":("1.0","MBBL"),"b":(None,"BCF"),"c":("2","MBBL")}
        a={"a":("1","MBBL",AT),"b":(None,"BCF",AT)}
        x=b.compare(p,a);self.assertEqual((x["common"],x["exact_numeric_or_both_null"],x["public_only_periods"]),(2,2,["c"]))
    def test_independent_mismatch_categories(self):
        p={"a":("2","MBBL"),"b":(None,"MBBL"),"c":("7","BCF"),"d":(None,"BCF")}
        a={"a":("1","MBBL",AT),"b":("2","MBBL",AT),"c":("7","MBBL",AT),"e":("1","MBBL",AT)}
        x=b.compare(p,a)
        self.assertEqual((x["numeric_mismatch"],x["null_mismatch"],x["unit_mismatch"],x["public_only_nulls"],x["prior_api_only_periods"]),(["a"],["b"],["c"],["d"],["e"]))
    def test_import_and_read_parser_no_network(self):
        with patch("urllib.request.OpenerDirector.open",side_effect=AssertionError("network forbidden")):
            candidate(b.BATCH[0])
if __name__=="__main__":unittest.main(verbosity=2)
