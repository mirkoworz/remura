"""New .179 gas-layout tests only; all fixtures synthetic; no provider/DB."""
import unittest
from dataclasses import replace
import gas_legacy_179 as m

def tbl(a):return "<table "+" ".join(f'{k}="{v}"' for k,v in a.items())+">"
def cell(t,a,s):return "<"+t+(" "+" ".join(f'{k}="{v}"' for k,v in a.items()) if a else "")+">"+s+"</"+t+">"
def row(cells,header=False):return '<tr bgcolor="#339999">'+"".join(cells)+"</tr>" if header else "<tr>"+"".join(cells)+"</tr>"
def month(label,pairs):
    vals=[label]+[v for pair in pairs for v in pair]+[""]*(10-2*len(pairs))
    return row([cell("td",{"class":cl},v) for cl,v in zip(["B6"]+["B5","B3"]*5,vals)])
SEP=row([cell("td",{"height":"5","colspan":"13"},"")])
H1=row([cell("th",{"width":"80","rowspan":"2","class":"G2"},"Year-Month")]+[cell("th",{"colspan":"2","class":"G2"},f"Week {i}") for i in range(1,6)],True)
H2=row([cell("th",{"width":"60","class":"G2"},"End Date")+cell("th",{"class":"G2"},"Value")]*5,True)
DEC=month("2026-Dec",[("12/04","3,001"),("12/11","2,993"),("12/18","2,985"),("12/25","2,910")])
JAN=month("2027-Jan",[("01/01","2,900")])
LEGEND=row([cell("td",{"class":"F2"},m.FOOT)])+row([cell("td",{"height":"10"},"")])
RELEASE=row([cell("td",{"class":"F2"},"Release Date: 1/2/2027")])+row([cell("td",{"class":"F2"},"Next Release Date: 1/7/2027")])
START=('<html><head><title>'+m.TITLE+'</title></head><body><table><tr><td class="Title1">'+m.TITLE+'</td><td class="F">Weekly</td><td><a href="'+m.XLS+'">Download Data</a></td></tr></table>')
DATA=tbl(m.CHILDREN[0])+H1+H2+DEC+SEP+JAN+"</table>"
WRAP=tbl(m.WRAPPER)+DATA+tbl(m.CHILDREN[1])+LEGEND+"</table>"+tbl(m.CHILDREN[2])+RELEASE+"</table>"
FIX=START+WRAP+"</body></html>"
def ingest(s=FIX,**overrides):
    raw=s.encode();r=m.Receipt(m.URL,"2027-01-02T07:33:29.473156+00:00",len(raw),m.sha(raw),"text/html",200,True)
    opts=dict(series=m.SERIES,raw=raw,receipt=replace(r,**overrides),start="2026-12-01",end="2027-01-02")
    return m.parse_candidate(**opts)
class GasTests(unittest.TestCase):
    def bad(self,s=FIX,**opts):
        with self.assertRaises(m.Reject):ingest(s,**opts)
    def test_exact_legacy(self):
        c=ingest();self.assertEqual(len(c.rows),5);self.assertEqual(c.rows[0][2],"3001");self.assertTrue(c.implicit_wrapper);self.assertEqual(c.annual_separators,1);self.assertEqual(c.gap_count,0);self.assertEqual(c.release_date,"2027-01-02");self.assertEqual(c.next_release_date,"2027-01-07")
    def test_explicit_closed_summary(self):self.assertFalse(ingest(FIX.replace("</body>","</table></body>")).implicit_wrapper)
    def test_null_not_zero(self):self.assertIsNone(ingest(FIX.replace("2,993","NA")).rows[1][2])
    def test_title_identity(self):self.bad(FIX.replace(m.TITLE,m.TITLE.replace("Billion","Million"),1))
    def test_visible_title_identity(self):self.bad(FIX.replace('class="Title1">'+m.TITLE,'class="Title1">Wrong'))
    def test_missing_download_identity(self):self.bad(FIX.replace(m.XLS,"unrelated.xls"))
    def test_wrong_frequency(self):self.bad(FIX.replace(">Weekly<",">Monthly<"))
    def test_wrong_summary(self):self.bad(FIX.replace('summary="'+m.TITLE+'"','summary="other"'))
    def test_duplicate_summary(self):self.bad(START+WRAP+"</table>"+WRAP+"</body></html>")
    def test_duplicate_child(self):self.bad(FIX.replace(DATA,DATA+DATA))
    def test_header_swap(self):self.bad(FIX.replace(H1+H2,H2+H1))
    def test_wrong_span(self):self.bad(FIX.replace('rowspan="2"','rowspan="1"'))
    def test_cell_class(self):self.bad(FIX.replace('class="B3"','class="B5"',1))
    def test_fake_header_outside(self):self.bad(START+DATA+WRAP.replace(H1,"")+"</body></html>")
    def test_nested_table(self):self.bad(FIX.replace("3,001","<table><tr><td>3,001</td></tr></table>"))
    def test_script_inside(self):self.bad(FIX.replace("3,001","<script>3,001</script>"))
    def test_unclosed_cell(self):self.bad(FIX.replace("3,001</td>","3,001"))
    def test_no_body_closure(self):self.bad(FIX.replace("</body>",""))
    def test_invalid_integer(self):
        for v in ("3,01","3.01","-100","3e3","1,23,456"):
            with self.subTest(v=v):self.bad(FIX.replace("3,001",v))
    def test_weekday(self):self.bad(FIX.replace("12/11","12/12"))
    def test_gap(self):self.bad(FIX.replace(DEC,month("2026-Dec",[("12/04","3001"),("12/18","2985"),("12/25","2910")])))
    def test_duplicate_date(self):self.bad(FIX.replace("12/11","12/04"))
    def test_month_mismatch(self):self.bad(FIX.replace("12/11","11/11"))
    def test_date_missing_value(self):self.bad(FIX.replace("2,993",""))
    def test_value_without_date(self):self.bad(FIX.replace("12/11",""))
    def test_annual_separator(self):self.bad(FIX.replace(SEP,""))
    def test_duplicate_separator(self):self.bad(FIX.replace(SEP,SEP+SEP))
    def test_legend(self):self.bad(FIX.replace(m.FOOT,"Other legend"))
    def test_release_future(self):self.bad(FIX.replace("Release Date: 1/2/2027","Release Date: 1/3/2027"))
    def test_next_release(self):self.bad(FIX.replace("Next Release Date: 1/7/2027","Next Release Date: 1/1/2027"))
    def test_invalid_receipt(self):
        self.bad(sha256="0"*64);self.bad(url=m.URL+"?x=1");self.bad(http_status=403);self.bad(content_type="application/json");self.bad(received_at="2027-01-02T07:33:29+00:00")
    def test_real_receipt_pin(self):self.bad(synthetic=False)
    def test_duplicate_attribute(self):self.bad(FIX.replace('rowspan="2"','rowspan="2" rowspan="2"'))
    def test_duplicate_title(self):self.bad(FIX.replace("</head>","<title>"+m.TITLE+"</title></head>"))
if __name__=="__main__":unittest.main(verbosity=2)
