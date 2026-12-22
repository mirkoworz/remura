"""Codec regression tests, no network. Real corpus roundtrip in benchmark separately."""
import unittest
from footprint_codec_bench_151 import encode,decode,encode_front,decode_front,compact_json,lexical_rows
class Test(unittest.TestCase):
    def setUp(self):
        self.rows=[["41.230000000000004","41.2301","0.07","0","0.07","0.07",False,False],
                   ["41.2301","41.23020000000001","0.07","0.3","-0.23","0.37",True,True],
                   ["41.23020000000001","41.2303","1e-07","1e-07","0.0","2e-07",False,True]]
    def test_exact(self):
        self.assertEqual(decode(encode(self.rows)),self.rows)
        self.assertEqual(decode_front(encode_front(self.rows)),self.rows)
    def test_adaptive_no_growth(self):
        sizes=[len(lexical_rows(self.rows)),len(compact_json(encode(self.rows))),len(compact_json(encode_front(self.rows)))]
        self.assertLessEqual(min(sizes),sizes[0])
    def test_invalid_mask(self):
        x=encode(self.rows);x["rows"][0][-1]=4
        with self.assertRaises(ValueError):decode(x)
    def test_invalid_index(self):
        x=encode(self.rows);x["rows"][0][0]=9999
        with self.assertRaises(ValueError):decode(x)
    def test_invalid_prefix(self):
        x=encode_front(self.rows);x["dict"]="z:0;0:1"
        with self.assertRaises(ValueError):decode_front(x)
    def test_no_rounding(self):
        x=encode_front(self.rows)
        self.assertIn("41.230000000000004",decode_front(x)[0])
if __name__=="__main__":unittest.main()
