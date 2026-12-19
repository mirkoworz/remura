import unittest
from collectors.ctrader_spot_pack import encode,decode,blocks,DAY
def row(seq=1,received=100,session="s",bid=100,ask=None):
 return (session,seq,received,None,None,"missing",bid,ask,None,0)
class TestPack(unittest.TestCase):
 def test_roundtrip(self):
  r=[row(),row(2,bid=None,ask=103)]
  self.assertEqual(decode(encode(r)),r)
 def test_day(self):
  self.assertEqual(len(list(blocks([row(),row(2,DAY)]))),2)
 def test_session(self):
  self.assertEqual(len(list(blocks([row(),row(1,session="t")]))),2)
 def test_digest(self):
  b=list(encode([row()]));b[-2]="f"*64
  with self.assertRaises(ValueError):decode(b)
 def test_index(self):
  b=list(encode([row()]));b[1]=7
  with self.assertRaises(ValueError):decode(b)
 def test_no_prices(self):
  with self.assertRaises(ValueError):encode([row(bid=None)])
 def test_out_of_order(self):
  with self.assertRaises(ValueError):encode([row(2),row(1)])
