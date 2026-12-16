import unittest
from causal_bars import *

def e(seq,t,b=None,a=None,s="a",pre=0,src=None,state="plausible_ms"):
    return s,seq,t*SECOND,t*1000 if src is None else src,state,b,a,pre

class CausalTests(unittest.TestCase):
    def runrows(self,*r):
        return list(reconstruct(r))
    def test_partial(self):
        r=self.runrows(e(1,1,100,102),e(2,2,100),e(3,3,a=102))
        self.assertEqual([x[1] for x in r],["session_start","missing_or_expired_side","valid"])
        self.assertEqual(r[-1][2:4],(202,2))
    def test_expiry(self):
        r=self.runrows(e(1,1,100,102),e(2,2,100,102),e(3,8,101))
        self.assertEqual(r[-1][1],"missing_or_expired_side")
    def test_exact_ttl(self):
        r=self.runrows(e(1,1,100,102),e(2,2,100,102),e(3,7,101))
        self.assertEqual(r[-1][1],"valid")
    def test_reconnect(self):
        r=self.runrows(e(1,1,100,102),e(2,2,100,102),e(1,3,101,s="b"),e(2,4,a=103,s="b"))
        self.assertIsNone(r[-1][2])
    def test_gap(self):
        r=self.runrows(e(1,1,100,102),e(2,2,100,102),e(3,100,101,103))
        self.assertEqual(r[-1][1],"gap_or_sequence")
    def test_sequence_gap(self):
        self.assertEqual(self.runrows(e(1,1),e(3,2,100,102))[-1][1],"gap_or_sequence")
    def test_pre_ack(self):
        self.assertIsNone(self.runrows(e(1,1,100,102,pre=1),e(2,2,100))[-1][2])
    def test_future(self):
        self.assertIsNone(self.runrows(e(1,1),e(2,2,100,102,src=3000))[-1][2])
    def test_old_source(self):
        self.assertIsNone(self.runrows(e(1,1),e(2,10,100,102,src=1000))[-1][2])
    def test_crossed(self):
        r=self.runrows(e(1,1),e(2,2,103,102),e(3,3,101))
        self.assertEqual(r[1][1],"crossed")
        self.assertIsNone(r[-1][2])
    def test_invalid_price(self):
        self.assertIsNone(self.runrows(e(1,1),e(2,2,0,102))[-1][2])
    def test_source_reverse(self):
        r=self.runrows(e(1,1),e(2,4,100,102),e(3,5,100,102,src=3000))
        self.assertIsNone(r[-1][2])
    def test_no_future_fill(self):
        r=self.runrows(e(1,1),e(2,2,100),e(3,3,a=102))
        self.assertIsNone(r[1][2])
    def test_bar_boundary(self):
        samples=self.runrows(e(1,1),e(2,59,100,102),e(3,60,101,103))
        b=aggregate(samples,0,2*MINUTE,1)
        self.assertEqual([x["mid2_ohlc"] for x in b],[[202]*4,[204]*4])
    def test_empty(self):
        b=aggregate([],0,MINUTE,1)[0]
        self.assertIsNone(b["mid2_ohlc"])
        self.assertEqual(b["status"],"no_events")
    def test_ohlc(self):
        s=self.runrows(e(1,1),e(2,2,100,102),e(3,3,105,107),e(4,4,98,100))
        b=aggregate(s,0,MINUTE,1)[0]
        self.assertEqual(b["mid2_ohlc"],[202,212,198,198])
        self.assertFalse(b["coverage_proven"])
    def test_exclude_end(self):
        s=[(MINUTE,"valid",202,2,False)]
        self.assertEqual(aggregate(s,0,MINUTE,1)[0]["events"],0)
    def test_alignment(self):
        with self.assertRaises(ValueError): aggregate([],1,MINUTE,1)

if __name__=="__main__": unittest.main()
