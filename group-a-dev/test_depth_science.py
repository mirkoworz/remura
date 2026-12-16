import unittest,json
from depth_science import *

def e(seq,t,up=(),gone=()):
    return seq,t*SECOND,json.dumps(dict(up=list(up),gone=list(gone)))
B=["1","bid",100,"100"]
A=["2","ask",102,"300"]

class DepthTests(unittest.TestCase):
    def replay(self,*rows):return list(replay(rows,0))
    def test_imbalance(self):
        r=self.replay(e(1,1,[B,A]),e(2,2))
        self.assertEqual(r[1]["imbalance"]["1"],-.5)
        self.assertIsNone(r[1]["imbalance"]["3"])
    def test_first_not_flow(self):
        r=self.replay(e(1,1,[B,A]))[0]
        self.assertIsNone(r["flow"]);self.assertFalse(r["eligible"])
    def test_remove(self):
        r=self.replay(e(1,1,[B,A]),e(2,2,gone=["1"]))[-1]
        self.assertEqual(r["flow"]["bid"]["removed_size_1e2"],100)
        self.assertEqual(r["state"],"one_sided")
    def test_update(self):
        r=self.replay(e(1,1,[B,A]),e(2,2,[["1","bid",100,"150"]]))[-1]
        self.assertEqual(r["flow"]["bid"]["added_size_1e2"],50)
        self.assertEqual(r["flow"]["bid"]["updated_id"],1)
    def test_reprice(self):
        r=self.replay(e(1,1,[B,A]),e(2,2,[["1","bid",99,"150"]]))[-1]
        self.assertEqual(r["flow"]["bid"]["removed_size_1e2"],100)
        self.assertEqual(r["flow"]["bid"]["added_size_1e2"],150)
    def test_unknown(self):
        r=self.replay(e(1,1,[B,A]),e(2,2,gone=["3"]),e(3,3))
        self.assertFalse(r[-1]["eligible"]);self.assertIsNone(r[-1]["flow"])
    def test_gap(self):
        r=self.replay(e(1,1,[B,A]),e(2,8),e(3,9))
        self.assertFalse(r[1]["eligible"]);self.assertTrue(r[2]["eligible"])
    def test_crossed(self):
        r=self.replay(e(1,1,[["1","bid",105,"100"],A]))[0]
        self.assertEqual(r["state"],"crossed_or_locked")
        self.assertIsNone(r["imbalance"]["1"])
    def test_sequence(self):
        with self.assertRaises(ValueError):self.replay(e(2,1,[B,A]))
    def test_reverse(self):
        with self.assertRaises(ValueError):self.replay(e(1,2),e(2,1))
    def test_duplicate(self):
        with self.assertRaises(ValueError):self.replay(e(1,1,[B,B]))
    def test_ambiguous(self):
        with self.assertRaises(ValueError):self.replay(e(1,1,[B],["1"]))
    def test_uint64(self):
        self.assertEqual(uint("18446744073709551615"),2**64-1)
        with self.assertRaises(ValueError):uint("18446744073709551616")
    def test_levels(self):
        book={1:("bid",100,1),2:("bid",100,2),3:("bid",99,3),4:("bid",98,4),
              5:("ask",102,2),6:("ask",103,3),7:("ask",104,5)}
        m=metrics(book)
        self.assertEqual(m["bid_levels"],3);self.assertEqual(m["imbalance"]["3"],0)
        self.assertEqual(m["largest_level_share"]["3"]["bid"],.4)
    def test_join_prior(self):
        self.assertEqual(join_spot({"received_us":3*SECOND},[SECOND,4*SECOND],
             [(SECOND,"valid",202,2,False,SECOND),(4*SECOND,"valid",210,2,False,4*SECOND)])["mid2"],202)
    def test_join_tie(self):
        self.assertEqual(join_spot({"received_us":SECOND},[SECOND],
             [(SECOND,"valid",202,2,False,SECOND)])["status"],"equal_time_ambiguous")
    def test_join_stale(self):
        self.assertEqual(join_spot({"received_us":7*SECOND},[SECOND],
             [(SECOND,"valid",202,2,False,SECOND)])["status"],"stale_spot")
    def test_join_invalid_no_fallback(self):
        self.assertEqual(join_spot({"received_us":3*SECOND},[SECOND,2*SECOND],
             [(SECOND,"valid",202,2,False,SECOND),(2*SECOND,"crossed",None,None,False,None)])["status"],"invalid_latest_spot")
    def test_join_no_prior(self):
        self.assertEqual(join_spot({"received_us":SECOND},[2*SECOND],
             [(2*SECOND,"valid",202,2,False,2*SECOND)])["status"],"no_prior_spot")
    def test_side_expiry_at_depth(self):
        rows=[("s",1,SECOND,1000,"plausible_ms",100,102,0),
              ("s",2,2*SECOND,2000,"plausible_ms",100,102,0),
              ("s",3,6*SECOND,6000,"plausible_ms",101,None,0)]
        samples=list(spot_samples(rows))
        self.assertEqual(samples[-1][-1],2*SECOND)
        self.assertEqual(join_spot({"received_us":8*SECOND},[x[0] for x in samples],samples)["status"],"expired_spot_side")
    def test_reset(self):
        self.assertEqual(self.replay(e(1,1,[A]))[0]["state"],"one_sided")

if __name__=="__main__":unittest.main()
