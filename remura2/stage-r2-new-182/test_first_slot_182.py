"""New targeted .182 first historical slot tests. Synthetic only."""
import unittest
from dataclasses import replace
import test_henry_182 as f
import henry_legacy_182 as m
JAN=f.month("1997-Jan",[("",""),("01/10","3.10"),("01/17","3.11"),("01/24","3.12"),("01/31","3.13")])
DATA=f.tbl(m.CHILDREN[0])+f.H1+f.H2+JAN+"</table>"
FIX=f.START+f.WRAP.replace(f.DATA,DATA)+"</body></html>"
def ingest(page):
    raw=page.encode();r=m.Receipt(m.URL,m.REAL_TIME,len(raw),m.sha(raw),"text/html",200,True)
    return m.parse_candidate(m.SERIES,raw,r,"1997-01-01","1997-01-31")
class FirstSlot(unittest.TestCase):
    def test_exact_observed_boundary(self):
        cap=ingest(FIX);self.assertEqual([x[0] for x in cap.rows],["1997-01-10","1997-01-17","1997-01-24","1997-01-31"]);self.assertEqual(cap.leading_days,9)
    def test_interior_missing_rejected(self):
        self.assertRaises(m.Reject,ingest,FIX.replace(f.cell("td",{"class":"B5"},"01/17")+f.cell("td",{"class":"B3"},"3.11"),f.cell("td",{"class":"B5"},"")+f.cell("td",{"class":"B3"},"")))
    def test_first_slot_no_value(self):
        self.assertRaises(m.Reject,ingest,FIX.replace(f.cell("td",{"class":"B5"},"")+f.cell("td",{"class":"B3"},""),f.cell("td",{"class":"B5"},"")+f.cell("td",{"class":"B3"},"3.14"),1))
    def test_other_year_no_exception(self):
        self.assertRaises(m.Reject,ingest,FIX.replace("1997-Jan","2003-Jan"))
    def test_wrong_first_date_rejected(self):
        self.assertRaises(m.Reject,ingest,FIX.replace("01/10","01/03"))
if __name__=="__main__":unittest.main(verbosity=2)
