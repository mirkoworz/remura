"""New targeted historical gap tests: explicit missing 2005-09-30 only."""
import unittest
import test_henry_182 as f
import henry_legacy_182 as m
SEP=f.month("2005-Sep",[("09/02","3.10"),("09/09","3.11"),("09/16","3.12"),("09/23","3.13")])
OCT=f.month("2005-Oct",[("10/07","3.14"),("10/14","3.15"),("10/21","3.16"),("10/28","3.17")])
DATA=f.tbl(m.CHILDREN[0])+f.H1+f.H2+SEP+OCT+"</table>"
FIX=f.START+f.WRAP.replace(f.DATA,DATA)+"</body></html>"
def ingest(page=FIX,start="2005-10-01",end="2005-10-31"):
    raw=page.encode();r=m.Receipt(m.URL,m.REAL_TIME,len(raw),m.sha(raw),"text/html",200,True)
    return m.parse_candidate(m.SERIES,raw,r,start,end)
class HistoricGap(unittest.TestCase):
    def test_explicit_gap_outside_window(self):
        cap=ingest();self.assertEqual(cap.historical_absent_periods,("2005-09-30",));self.assertNotIn("2005-09-30",[x[0] for x in cap.rows]);self.assertEqual(cap.gap_count,0)
    def test_gap_in_window_rejected(self):
        self.assertRaises(m.Reject,ingest,FIX,"2005-09-01","2005-10-31")
    def test_unrelated_gap_rejected(self):
        self.assertRaises(m.Reject,ingest,FIX.replace(OCT,f.month("2005-Oct",[("10/07","3.14"),("10/21","3.16"),("10/28","3.17")])))
    def test_larger_gap_rejected(self):
        self.assertRaises(m.Reject,ingest,FIX.replace(SEP,f.month("2005-Sep",[("09/02","3.10"),("09/09","3.11"),("09/16","3.12")])))
if __name__=="__main__":unittest.main(verbosity=2)
