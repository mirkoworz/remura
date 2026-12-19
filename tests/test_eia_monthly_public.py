import unittest
from collectors.eia_monthly_public import normalize,HEADER
from collectors.eia_energy import Reject
S="NG.N9070US2.M";AT="2026-12-19T13:00:00+00:00"
def make(title="U.S. Dry Natural Gas Production (Million Cubic Feet)",year="2026",values=None):
 v=values if values is not None else ["1,234","NA"]+["1"]*9+[""]
 row=lambda tag,items:"<tr>"+"".join("<"+tag+">"+i+"</"+tag+">" for i in items)+"</tr>"
 return ("<html><title>"+title+"</title><table>"+row("th",HEADER)+row("td",[year]+v)+"</table><p>Release Date: 11/30/2026</p></html>").encode()
class TestPublicMonthly(unittest.TestCase):
 def test_valid(self):
  r,date=normalize(make(),S,AT);self.assertEqual(len(r),11);self.assertEqual(r[0][2],"1234");self.assertIsNone(r[1][2]);self.assertEqual(date,"2026-11-30")
 def test_title(self):
  with self.assertRaises(Reject):normalize(make(title="Other"),S,AT)
 def test_width(self):
  with self.assertRaises(Reject):normalize(make(values=["1"]*2),S,AT)
 def test_number(self):
  with self.assertRaises(Reject):normalize(make(values=["1,2"]+["1"]*11),S,AT)
 def test_separator(self):
  raw=make().replace(b"<tr><td>2026</td>",b"<tr><td>2025</td>"+b"<td>1</td>"*12+b"</tr><tr><td></td></tr><tr><td>2026</td>")
  r,_=normalize(raw,S,AT);self.assertEqual(len(r),23);self.assertEqual(r[0][0],"2025-01");self.assertEqual(r[-1][0],"2026-11")
 def test_trailing_blank(self):
  r,_=normalize(make(values=["1"]*3+[""]*9),S,AT);self.assertEqual(len(r),3)
