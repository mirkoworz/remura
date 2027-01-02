"""Only new price-specific synthetic and identity tests, no network/DB."""
import unittest
from dataclasses import replace
import henry_legacy_182 as m
import compare_henry_182 as c

def tbl(a):return "<table "+" ".join(f'{k}="{v}"' for k,v in a.items())+">"
def cell(t,a,s):return "<"+t+(" "+" ".join(f'{k}="{v}"' for k,v in a.items()) if a else "")+">"+s+"</"+t+">"
def row(cells,header=False):return '<tr bgcolor="#339999">'+"".join(cells)+"</tr>" if header else "<tr>"+"".join(cells)+"</tr>"
def month(label,pairs):
    vals=[label]+[v for pair in pairs for v in pair]+[""]*(10-2*len(pairs))
    return row([cell("td",{"class":cl},v) for cl,v in zip(["B6"]+["B5","B3"]*5,vals)])
SEP=row([cell("td",{"height":"5","colspan":"13"},"")])
H1=row([cell("th",{"width":"80","rowspan":"2","class":"G2"},"Year-Month")]+[cell("th",{"colspan":"2","class":"G2"},f"Week {i}") for i in range(1,6)],True)
H2=row([cell("th",{"width":"60","class":"G2"},"End Date")+cell("th",{"class":"G2"},"Value")]*5,True)
DEC=month("2026-Dec",[("12/04","3.10"),("12/11","2.99"),("12/18","2.98"),("12/25","2.91")])
JAN=month("2027-Jan",[("01/01","2.90")])
LEGEND=row([cell("td",{"class":"F2"},m.FOOT)])+row([cell("td",{"height":"10"},"")])
RELEASE=row([cell("td",{"class":"F2"},"Release Date: 1/2/2027")])+row([cell("td",{"class":"F2"},"Next Release Date: 1/7/2027")])
START=('<html><head><title>'+m.TITLE+'</title></head><body><table><tr><td class="Title1">'+m.TITLE+'</td><td class="F">Weekly</td><td><a href="'+m.XLS+'">Download Data</a></td></tr></table>')
DATA=tbl(m.CHILDREN[0])+H1+H2+DEC+SEP+JAN+"</table>"
WRAP=tbl(m.WRAPPER)+DATA+tbl(m.CHILDREN[1])+LEGEND+"</table>"+tbl(m.CHILDREN[2])+RELEASE+"</table>"
FIX=START+WRAP+"</body></html>"
def ingest(s=FIX,**overrides):
    raw=s.encode();r=m.Receipt(m.URL,"2027-01-02T11:51:10.991938+00:00",len(raw),m.sha(raw),"text/html",200,True)
    opts=dict(series=m.SERIES,raw=raw,receipt=replace(r,**overrides),start="2026-12-01",end="2027-01-02")
    return m.parse_candidate(**opts)
class HenryTests(unittest.TestCase):
    def bad(self,s=FIX,**opts):
        with self.assertRaises(m.Reject):ingest(s,**opts)
    def test_exact_price_and_unit(self):
        cap=ingest();self.assertEqual([x[2] for x in cap.rows],["3.10","2.99","2.98","2.91","2.90"]);self.assertEqual({x[3] for x in cap.rows},{"$/MMBTU"})
    def test_zero_preserved(self):self.assertEqual(ingest(FIX.replace("3.10","0.00")).rows[0][2],"0.00")
    def test_trailing_zero_preserved(self):self.assertEqual(m.number("10.00"),"10.00")
    def test_price_format_strict(self):
        for v in ("310","3.1","3.100","3,10","3e0","NaN","Inf","3.1.0","-3.10","03.10","+3.10","1,000.00"):
            with self.subTest(v=v):self.bad(FIX.replace("3.10",v))
    def test_null_not_zero(self):self.assertIsNone(ingest(FIX.replace("3.10","NA")).rows[0][2])
    def test_storage_title_rejected(self):self.bad(FIX.replace(m.TITLE,"Lower 48 States Natural Gas Working Underground Storage (Billion Cubic Feet)"))
    def test_storage_download_rejected(self):self.bad(FIX.replace(m.XLS,"../hist_xls/NW2_EPG0_SWO_R48_BCFw.xls"))
    def test_wrong_series_rejected(self):
        raw=FIX.encode();r=m.Receipt(m.URL,m.REAL_TIME,len(raw),m.sha(raw),"text/html",200,True)
        with self.assertRaises(m.Reject):m.parse_candidate("NG.NW2_EPG0_SWO_R48_BCF.W",raw,r,"2026-12-01","2027-01-02")
    def test_real_receipt_pin(self):self.bad(synthetic=False)
    def test_decimal_exact_not_float(self):
        d="2026-12-11";old={d:("3.100","$/MMBTU","receipt")}
        self.assertEqual(c.compare({d:("3.10","$/MMBTU")},old)["exact_numeric_or_both_null"],1)
        self.assertEqual(c.compare({d:("3.10","$/MMBTU")},{d:("3.100000000000000001","$/MMBTU","receipt")})["numeric_mismatch"],[d])
    def test_unit_mismatch_even_equal_price(self):
        d="2026-12-11";self.assertEqual(c.compare({d:("3.10","$/MMBTU")},{d:("3.10","BCF","receipt")})["unit_mismatch"],[d])
    def test_missing_and_new_null_distinguished(self):
        d="2026-12-11";n="2026-12-18";ov=c.compare({n:(None,"$/MMBTU")},{d:("3.10","$/MMBTU","receipt")})
        self.assertEqual(ov["prior_api_only_periods"],[d]);self.assertEqual(ov["public_only_nulls"],[n])
if __name__=="__main__":unittest.main(verbosity=2)
