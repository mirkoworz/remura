import unittest
from collectors.treasury_tic_history import parse_line,value,normalize,PERIODS
class TestHistory(unittest.TestCase):
 def test_number(self):
  self.assertEqual(value("1,234"),"1234");self.assertIsNone(value("n.a."))
  for s in ("1,2","", "NaN","1.5"):
   with self.assertRaises(ValueError):value(s)
 def test_country(self):
  self.assertEqual(parse_line('"Austria",10189,"2011-09","5,367",4175,1192',6,("a","b","c")),("10189","2011-09","Austria",("5367","4175","1192")))
 def test_world(self):
  self.assertEqual(parse_line('"2011-Nov","n.a.",0',3,None),("99996","2011-11","Grand Total",(None,"0")))
 def test_reject(self):
  for line in ('"Austria",10189,"2024-01",1,2,3','"Austria",10189,"2011-09",1,2','"Austria",1018,"2011-09",1,2,3'):
   with self.assertRaises(ValueError):parse_line(line,6,("a","b","c"))
 def test_header(self):
  with self.assertRaises(ValueError):normalize("slt3d_globl.csv",b"fake")
 def test_periods(self):
  self.assertEqual(len(PERIODS),137)
