import unittest
from collectors.ctrader_depth import Book,decode,uint
def event(new=(),gone=(),aid=1,sid=2):
    return {"payloadType":2155,"payload":{"ctidTraderAccountId":aid,"symbolId":sid,"newQuotes":list(new),"deletedQuotes":list(gone)}}
def q(i,side,price=110000,size=100):
    return {"id":i,side:price,"size":size}
class Depth(unittest.TestCase):
    def setUp(self):self.b=Book(1,2)
    def test_scales_and_uint64(self):
        self.b.apply(event([q(str(2**64-1),"bid",size="500")]),100,1)
        self.assertEqual(self.b.view(100)["bid"],[(110000,500)])
    def test_aggregate_and_update(self):
        self.b.apply(event([q(1,"bid"),q(2,"bid"),q(3,"ask",110001)]),100,1)
        self.assertEqual(self.b.view(100)["bid"],[(110000,200)])
        self.b.apply(event([q(1,"bid",size=500)],[2]),101,2)
        self.assertEqual(self.b.view(101)["bid"],[(110000,500)])
        self.assertEqual(self.b.view(101)["state"],"observed_partial")
        self.assertFalse(self.b.view(101)["snapshot_complete"])
    def test_unknown_delete(self):
        self.b.apply(event(gone=[99]),100,1);self.assertEqual(self.b.unknown_deletes,1)
    def test_reset(self):
        self.b.apply(event([q(1,"bid")]),100,1);self.b.reset()
        self.assertEqual(self.b.view(100)["state"],"empty");self.assertEqual(self.b.sequence,0)
    def test_stale(self):
        self.b.apply(event([q(1,"bid")]),100,1)
        self.assertEqual(self.b.view(6000100)["state"],"stale")
    def test_crossed(self):
        self.b.apply(event([q(1,"bid",110002),q(2,"ask",110001)]),100,1)
        self.assertEqual(self.b.view(100)["state"],"crossed_or_locked")
    def test_gap(self):
        with self.assertRaises(ValueError):self.b.apply(event(),100,2)
        self.assertTrue(self.b.invalid)
    def test_atomic_bad_event(self):
        self.b.apply(event([q(1,"bid")]),100,1)
        with self.assertRaises(ValueError):self.b.apply(event([q(2,"ask"),q(2,"bid")],[1]),101,2)
        self.assertEqual(set(self.b.quotes),{1});self.assertTrue(self.b.invalid)
    def test_wrong_identity(self):
        with self.assertRaises(ValueError):decode(event(aid=9),1,2)
    def test_dual_side(self):
        with self.assertRaises(ValueError):decode(event([{"id":1,"bid":110000,"ask":110001,"size":1}]),1,2)
    def test_delete_update_conflict(self):
        with self.assertRaises(ValueError):decode(event([q(1,"bid")],[1]),1,2)
    def test_uint(self):
        for v in (True,-1,2**64,"-1",1.5):
            with self.assertRaises(ValueError):uint(v)
    def test_zero_placeholder(self):
        self.assertEqual(decode(event([{"id":0,"bid":0,"ask":110001,"size":1}]),1,2)[0][0].side,"ask")
    def test_sort(self):
        self.b.apply(event([q(1,"bid",109999),q(2,"bid",110000),q(3,"ask",110002),q(4,"ask",110001)]),100,1)
        self.assertEqual(self.b.view(100,1)["bid"],[(110000,100)])
        self.assertEqual(self.b.view(100,1)["ask"],[(110001,100)])
    def test_receipt_reversal(self):
        self.b.apply(event(),100,1)
        with self.assertRaises(ValueError):self.b.apply(event(),99,2)
