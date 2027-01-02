"""R2-NEW.180 targeted flow-unit, series-scope, coverage tests; no HTTP/DB."""
from datetime import date,timedelta
from types import SimpleNamespace
import sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path("/srv/remura2")
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/"stage-r2-new-177"));sys.path.insert(0,str(ROOT/"stage-r2-new-180"))
import eia_weekly_public_180 as m
import batch_public_180 as b
from test_eia_weekly_public_177 import fixture,AT
def candidate(series,**kw):
    raw=fixture(series)
    rec=m.Receipt(m.SOURCES[series].url,AT,len(raw),m.sha(raw),"text/html",200,False)
    from dataclasses import replace
    return m.parse_candidate(series,raw,replace(rec,**kw),"2025-01-01","2025-01-31")
def dataset():
    dates=[(date(2025,12,5)+timedelta(days=i*7)).isoformat() for i in range(56)]
    old={d:(str(i),"MBBL/D","2026-12-18T19:30:21.211734+00:00") for i,d in enumerate(dates[:54])}
    pub={d:(str(i),"MBBL/D") for i,d in enumerate(dates)}
    cap=SimpleNamespace(selected=tuple((d,"WCRFPUS2",v,u,"x") for d,(v,u) in pub.items()),release_date=b.EXPECTED_RELEASE,gap_count=0,leading_days=6,trailing_days=8)
    return old,pub,cap
class FlowTests(unittest.TestCase):
    def test_exact_flow_contract(self):
        want=("PET.WCRFPUS2.W","PET.WCRIMUS2.W","PET.WCREXUS2.W","PET.WCRRIUS2.W")
        self.assertEqual(b.BATCH,want)
        self.assertEqual(m.SOURCES[want[0]].url,"https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?f=w&n=pet&s=wcrfpus2")
        for s in want:
            with self.subTest(s=s),patch("urllib.request.OpenerDirector.open",side_effect=AssertionError("network forbidden")):
                c=candidate(s);self.assertEqual({x[3] for x in c.rows},{"MBBL/D"});self.assertIn("per Day",m.SOURCES[s].title)
    def test_outside_flow_scope(self):
        for s in ("PET.WCESTUS1.W","PET.WCSSTUS1.W","NG.NW2_EPG0_SWO_R48_BCF.W","PET.WRPUPUS2.W"):
            with self.subTest(s=s),self.assertRaises(m.Reject):candidate(s)
    def test_url_case_not_alias(self):
        with self.assertRaises(m.Reject):candidate(b.BATCH[0],url=m.SOURCES[b.BATCH[0]].url.upper())
    def test_exact_54_56_coverage(self):
        o,p,c=dataset();self.assertTrue(b.coverage(c,b.compare(p,o),o,[]))
    def test_incomplete_prior_held(self):
        o,p,c=dataset();o.pop(min(o));self.assertFalse(b.coverage(c,b.compare(p,o),o,[]))
    def test_wrong_unit_held(self):
        o,p,c=dataset();d=min(p);p[d]=(p[d][0],"MBBL");self.assertFalse(b.coverage(c,b.compare(p,o),o,[]))
    def test_missing_new_week_held(self):
        o,p,c=dataset();p.pop(max(p));self.assertFalse(b.coverage(c,b.compare(p,o),o,[]))
    def test_new_null_held(self):
        o,p,c=dataset();p[max(p)]=(None,"MBBL/D");self.assertFalse(b.coverage(c,b.compare(p,o),o,[]))
    def test_ambiguous_prior_held(self):
        o,p,c=dataset();self.assertFalse(b.coverage(c,b.compare(p,o),o,[min(o)]))
    def test_numeric_difference_held(self):
        o,p,c=dataset();p[min(p)]=("999","MBBL/D");self.assertFalse(b.coverage(c,b.compare(p,o),o,[]))
    def test_stale_release_or_misaligned_window_held(self):
        for k,v in (("release_date","2026-12-23"),("gap_count",1),("leading_days",7),("trailing_days",15)):
            o,p,c=dataset();setattr(c,k,v);self.assertFalse(b.coverage(c,b.compare(p,o),o,[]))
    def test_real_flow_receipt_memory_write_rejected(self):
        import sqlite3
        with sqlite3.connect(":memory:") as d:
            m.setup_memory(d)
            with self.assertRaises(m.Reject):m.stage_memory(d,candidate(b.BATCH[0]))
            self.assertEqual(d.execute("select count(*) from eia_captures").fetchone()[0],0)
if __name__=="__main__":unittest.main(verbosity=2)
