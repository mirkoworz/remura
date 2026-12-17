import unittest
from fusion_science import *
from test_cot_science import row as cotrow
def spot(seq,t,b=100,a=102,s="s"):
    return s,seq,t,t//1000,"plausible_ms",b,a,0
def fixture():
    # 2 M15 windows, with warmup and a tick every second.
    return [spot(i+1,t*SECOND,100+i%2,102+i%2) for i,t in enumerate(range(840,2701))]
class FusionTests(unittest.TestCase):
    def test_epoch(self):self.assertEqual(us(dt(123456789)),123456789)
    def test_dst(self):
        self.assertTrue(sessions(us("2026-07-06T07:30:00Z"))["london"])
        self.assertFalse(sessions(us("2026-12-07T07:30:00Z"))["london"])
        self.assertTrue(sessions(us("2026-07-06T12:30:00Z"))["new_york"])
        self.assertFalse(sessions(us("2026-12-07T12:30:00Z"))["new_york"])
    def test_weekend(self):self.assertFalse(any(sessions(us("2026-12-19T13:00:00Z")).values()))
    def test_window(self):self.assertIsNotNone(window(fixture(),900*SECOND,1800*SECOND)[0])
    def test_no_future(self):
        f=fixture();a,b=900*SECOND,1800*SECOND
        self.assertEqual(window(f,a,b),window([r for r in f if r[2]<b],a,b))
    def test_missing_end(self):
        self.assertIsNone(window([r for r in fixture() if r[2]<1790*SECOND],900*SECOND,1800*SECOND)[0])
    def test_tied_endpoint(self):
        f=fixture();i=next(i for i,r in enumerate(f) if r[2]==900*SECOND)
        r=list(f[i]);r[1]+=1;f.insert(i+1,tuple(r))
        self.assertIsNone(window(f,900*SECOND,1800*SECOND)[0])
    def test_session_switch(self):
        f=[r if r[2]<1300*SECOND else ("new",*r[1:]) for r in fixture()]
        self.assertIsNone(window(f,900*SECOND,1800*SECOND)[0])
    def test_previous_required(self):
        r=build(fixture(),[],900*SECOND,2700*SECOND)
        self.assertIsNone(r[0]["micro"]);self.assertIsNotNone(r[1]["micro"])
        self.assertFalse(r[1]["common"])
    def test_cot_before(self):
        r=[cotrow(n=48),cotrow(n=49)]
        self.assertIsNone(cot_at(r,us("2026-12-15T14:00:00Z")))
    def test_cot_available(self):
        # two Tuesday dates within 14d at cutoff
        r=[cotrow(n=47),cotrow(n=48)]
        self.assertIsNotNone(cot_at(r,us("2026-12-16T12:00:00Z")))
    def test_cost(self):
        r=quote_cost((100000,100010),(100030,100040),0,0)
        self.assertEqual(r,{"long_net_pips":2,"short_net_pips":-4})
        self.assertAlmostEqual(quote_cost((100000,100010),(100030,100040))["long_net_pips"],.9)
    def test_bad_cost(self):
        with self.assertRaises(ValueError):quote_cost((2,1),(3,4))
    def test_folds(self):
        self.assertEqual(list(folds(["a","b","c","d","e"],2,2,1)),
                         [{"train":["a","b"],"embargo":["c"],"test":["d","e"]}])
    def test_insufficient(self):self.assertEqual(list(folds(["a","b"])),[])
if __name__=="__main__":unittest.main()
