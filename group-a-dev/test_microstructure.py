import unittest
from microstructure import *
def s(seq,t,b=100,a=102,session="s",pre=0):
    return session,seq,t*SECOND,t*1000,"plausible_ms",b,a,pre
def d(seq,t,session="d"):
    return session,seq,t*SECOND,'{"up":[["1","bid",100,"100"]],"gone":[]}'

class MicroTests(unittest.TestCase):
    def test_union(self):self.assertEqual(union_us([(0,3),(2,5),(7,8)]),6)
    def test_empty(self):
        r=spot_frame([],0,MINUTE);self.assertIsNone(r["tick_rate"]);self.assertFalse(r["eligible"])
    def test_no_future(self):
        r=spot_frame([s(1,1),s(2,2),s(3,61)],0,MINUTE)
        self.assertEqual(r["coverage"],0)
    def test_expiry(self):
        r=spot_frame([s(1,1),s(2,2),s(3,20)],0,MINUTE)
        self.assertEqual(r["coverage"],5/60);self.assertIsNone(r["path_pips"])
    def test_path(self):
        r=spot_frame([s(1,1),s(2,2),s(3,3,101,103),s(4,4)],0,MINUTE)
        self.assertEqual(r["path_pips"],.2);self.assertEqual(r["efficiency"],0)
    def test_flat(self):
        r=spot_frame([s(1,1),s(2,2),s(3,3)],0,MINUTE)
        self.assertTrue(r["flat_observed"]);self.assertIsNone(r["updates_per_path_pip"])
    def test_no_bridge(self):
        r=spot_frame([s(1,1),s(2,2),s(4,3,120,122),s(5,4,125,127)],0,MINUTE)
        self.assertIsNone(r["path_pips"])
    def test_sessions(self):
        r=spot_frame([s(1,1),s(2,2),s(1,3,session="b"),s(2,4,session="b")],0,MINUTE)
        self.assertEqual(r["sessions"],2);self.assertFalse(r["eligible"])
    def test_pre_ack(self):
        r=spot_frame([s(1,1,pre=1),s(2,2)],0,MINUTE)
        self.assertEqual(r["events"],1);self.assertEqual(r["pre_ack"],1)
    def test_boundary(self):
        r=frames([s(1,59),s(2,60),s(3,61)],[],0,2*MINUTE,1)
        self.assertEqual([x["spot"]["events"] for x in r],[1,2])
    def test_depth_empty(self):
        r=depth_frame([],0,MINUTE);self.assertFalse(r["eligible"])
    def test_depth_gap(self):
        r=depth_frame([d(1,1),d(2,59)],0,MINUTE);self.assertFalse(r["eligible"])
    def test_depth_multiple(self):
        r=depth_frame([d(1,1),d(1,2,"e")],0,MINUTE);self.assertFalse(r["eligible"])
    def test_depth_coverage(self):
        r=depth_frame([d(i+1,t) for i,t in enumerate(range(1,60,5))],0,MINUTE)
        self.assertTrue(r["eligible"]);self.assertEqual(r["events"],12)
    def test_depth_sequence_break(self):
        rows=[d(i+1+(i>3),t) for i,t in enumerate(range(1,60,5))]
        r=depth_frame(rows,0,MINUTE)
        self.assertEqual(r["discontinuities"],1);self.assertFalse(r["eligible"])
    def test_spot_break_in_window(self):
        rows=[s(i+1+(i>25),i+58) for i in range(62)]
        r=spot_frame(rows,MINUTE,2*MINUTE)
        self.assertEqual(r["discontinuities"],1);self.assertFalse(r["eligible"])
    def test_constant(self):self.assertIsNone(pearson([1,1,1],[1,2,3]))
    def test_pearson(self):self.assertAlmostEqual(pearson([1,2,3],[2,4,6]),1)
    def test_eligible_and_prior(self):
        rows=[s(i+1,i+58,100+(i%2),102+(i%2)) for i in range(122)]
        rs=frames(rows,[],MINUTE,3*MINUTE,1)
        self.assertTrue(rs[0]["spot"]["eligible"])
        self.assertIsNotNone(rs[1]["spot"]["tick_rate_ratio_prior"])
    def test_persistence(self):
        r=spot_frame([s(1,1),s(2,2),s(3,3)],0,MINUTE)
        self.assertEqual(r["unchanged_pair_seconds"],1)
if __name__=="__main__":unittest.main()
