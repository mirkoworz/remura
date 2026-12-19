import unittest
from collectors.ctrader_depth_pack import encode,decode,groups,replay,DAY
def row(seq=1,received=10,session="s",text='{"up":[["18446744073709551615","bid",100,"500"]],"gone":[]}'):
 return (session,seq,received,text)
class TestDepthPack(unittest.TestCase):
 def test_exact(self):
  r=[row(),row(2,text=' { "up": [], "gone": ["18446744073709551615"] } ')]
  self.assertEqual(decode(encode(r)),r);self.assertEqual(replay(r),replay(decode(encode(r))))
 def test_day(self):
  self.assertEqual(len(list(groups([row(),row(2,DAY)]))),2)
 def test_session(self):
  self.assertEqual(len(list(groups([row(),row(session="t")]))),2)
 def test_gap(self):
  with self.assertRaises(ValueError):list(groups([row(),row(3)]))
 def test_prefix(self):
  with self.assertRaises(ValueError):list(groups([row(2)]))
 def test_corrupt(self):
  b=list(encode([row()]));b[-2]="f"*64
  with self.assertRaises(ValueError):decode(b)
 def test_index(self):
  b=list(encode([row()]));b[2]=9
  with self.assertRaises(ValueError):decode(b)
 def test_bound(self):
  with self.assertRaises(ValueError):encode([row(text="x"*(1024**2+1))])
