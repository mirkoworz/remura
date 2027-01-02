"""R2-NEW.181 new series/URL scope and ledger transition tests; no HTTP or real DB.
Unchanged coverage/Decimal comparison tested in .180; not rerun here.
"""
import sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path("/srv/remura2")
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/"stage-r2-new-177"));sys.path.insert(0,str(ROOT/"stage-r2-new-181"))
import eia_weekly_public_181 as m
import batch_public_181 as b
from test_eia_weekly_public_177 import fixture,AT
from dataclasses import replace
IDS=("PET.WRPUPUS2.W","PET.WGFUPUS2.W","PET.WDIUPUS2.W","PET.WKJUPUS2.W")
URL_BASE="https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?f=W&n=PET&s="
def candidate(series,**kw):
    raw=fixture(series)
    rec=m.Receipt(m.SOURCES[series].url,AT,len(raw),m.sha(raw),"text/html",200,False)
    return m.parse_candidate(series,raw,replace(rec,**kw),"2025-01-01","2025-01-31")
class MockLedger:
    def __init__(self,budget,rows):self.budget=budget;self.rows=rows;self.readonly=False;self.query_only=False
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def execute(self,sql,args=()):
        if sql=="PRAGMA query_only=ON":self.query_only=True;return self
        assert self.query_only
        if sql.startswith("select used,cap"):self.result=self.budget
        elif sql.startswith("select request_id,units"):
            assert "R2-NEW.181:" in sql;self.result=self.rows
        else:raise AssertionError("unexpected query")
        return self
    def fetchone(self):return self.result
    def fetchall(self):return self.result
def ledger(s,budget,rows):
    mock=MockLedger(budget,rows)
    with patch("batch_public_181.sqlite3.connect",return_value=mock) as conn:
        result=b.quota_guard(s)
        conn.assert_called_once_with("file:/srv/remura2/data/remura.sqlite?mode=ro",uri=True)
        assert mock.query_only
        return result
class ProductTests(unittest.TestCase):
    def test_exact_product_binding(self):
        self.assertEqual(b.BATCH,IDS)
        for series,suffix in zip(IDS,("WRPUPUS2","wgfupus2","WDIUPUS2","WKJUPUS2")):
            with self.subTest(s=series),patch("urllib.request.OpenerDirector.open",side_effect=AssertionError("network forbidden")):
                c=candidate(series)
                self.assertEqual(m.SOURCES[series].url,URL_BASE+suffix)
                self.assertIn("Product Supplied",m.SOURCES[series].title)
                self.assertEqual({x[3] for x in c.rows},{"MBBL/D"})
    def test_no_alias_gasoline_url(self):
        with self.assertRaises(m.Reject):candidate(IDS[1],url=URL_BASE+"WGFUPUS2")
    def test_previous_and_final_price_outside_scope(self):
        for series in ("PET.WCRFPUS2.W","PET.WCSSTUS1.W","NG.NW2_EPG0_SWO_R48_BCF.W","NG.RNGWHHD.W"):
            with self.subTest(s=series),self.assertRaises(m.Reject):candidate(series)
    def test_ledger_four_transitions(self):
        for i,s in enumerate(IDS):
            rows=sorted((b.request_id(p),1) for p in IDS[:i])
            with self.subTest(s=s):self.assertTrue(ledger(s,(10+i,24),rows))
        self.assertEqual(len({b.request_id(s) for s in IDS}),4)
    def test_ledger_unexpected_extra_or_stale_rejected(self):
        self.assertFalse(ledger(IDS[0],(11,24),[]))
        self.assertFalse(ledger(IDS[0],(10,24),[(b.request_id(IDS[0]),1)]))
        self.assertFalse(ledger(IDS[1],(11,24),[(b.request_id(IDS[2]),1)]))
        self.assertFalse(ledger(IDS[1],(11,24),[(b.request_id(IDS[0]),2)]))
    def test_ledger_wrong_cap_rejected(self):
        self.assertFalse(ledger(IDS[0],(10,25),[]))
if __name__=="__main__":unittest.main(verbosity=2)
