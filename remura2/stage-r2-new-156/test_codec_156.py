"""R2-NEW.156 synthetic regression tests; never write production."""
import copy,json,unittest
from footprint_codec_156 import encode,decode,choose,compact,ENCODING,OVERHEAD,MAX_WIRE
R=[["41.230000000000004","41.2301","0.07","0","0.07","0.07",False,False],
   ["41.2301","41.23020000000001","0.07","0.3","-0.23","0.37",True,True],
   ["41.23020000000001","41.2303","1e-07","1e-07","-0.0","2e-07",False,True],
   ["null","0","0.0","1E+08","-0","0",True,False]]
def obj(s):return {"encoding":ENCODING,"rows":s}
class Tests(unittest.TestCase):
 def test_exact(self):
  x,n=encode(R);self.assertEqual(n,len(R));self.assertEqual(decode(x,n),R)
 def test_tight_prefix(self):
  rows=R*100;v,n=encode(rows,1000);self.assertLess(n,len(rows));self.assertEqual(decode(v,n),rows[:n]);self.assertLessEqual(len(compact(v)),1000)
 def test_legacy_fallback(self):
  r=[["1","2","3","4","5","6",False,False]];self.assertEqual(choose(r,100)['encoding'],"legacy")
 def test_2048_cap(self):
  rows=[["0"]*6+[False,False]]*2049;v,n=encode(rows);self.assertEqual(n,2048);self.assertEqual(decode(v,n),rows[:2048])
 def test_invalid_input(self):
  with self.assertRaises(ValueError):encode([["01","2","3","4","5","6",False,False]])
 def test_unknown_reference(self):
  with self.assertRaises(ValueError):decode(obj("0,0,0,0,0,0,0"))
 def test_duplicate_definition(self):
  with self.assertRaises(ValueError):decode(obj("!1,!1,0,0,0,0,0"))
 def test_prefix_bounds(self):
  with self.assertRaises(ValueError):decode(obj("~g:2,!1,0,0,0,0,0"))
 def test_bad_mask(self):
  with self.assertRaises(ValueError):decode(obj("!1,0,0,0,0,0,4"))
 def test_wrong_count(self):
  v,n=encode(R)
  with self.assertRaises(ValueError):decode(v,n+1)
 def test_wire_limit(self):
  with self.assertRaises(ValueError):decode(obj("a"*MAX_WIRE))
 def test_bad_lexeme(self):
  with self.assertRaises(ValueError):decode(obj("!NaN,!1,0,0,0,0,0"))
 def test_noncanonical_ref(self):
  with self.assertRaises(ValueError):decode(obj("!1,00,0,0,0,0,0"))
 def test_zero_budget(self):
  self.assertEqual(choose(R,0)['sent_rows'],0)
if __name__=="__main__":unittest.main(verbosity=2)
