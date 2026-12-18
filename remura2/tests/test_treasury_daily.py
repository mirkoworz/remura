import unittest
from collectors.treasury_daily import plan,compare,run,PAIRS
T="2026-12-18T06:00:00Z"
class TreasuryDaily(unittest.TestCase):
    def test_plan(self):
        self.assertEqual(plan(T),("2026-12-05","2026-12-18"))
        self.assertEqual(plan(T,79),("2026-10-01","2026-12-18"))
        for n in (0,91,True):
            with self.assertRaises(ValueError):plan(T,n)
    def test_compare(self):
        a={x:"100.00" for x,y in PAIRS}
        b={y:"100" for x,y in PAIRS}
        a["high_yield"]=None;b["high_yield"]=None
        a["total_accepted"]=None
        b["dir_bid_comp_par_awarded"]="99"
        r=compare({1:a,2:a},{1:b,3:b})
        self.assertEqual((r["common"],r["old_only"],r["new_only"]),(1,1,1))
        self.assertEqual(r["fields"]["offering_amt:offering_amt"]["equal"],1)
        self.assertEqual(r["fields"]["high_yield:high_yield"]["both_missing"],1)
        self.assertEqual(r["fields"]["total_accepted:grand_total_par_awarded"]["one_missing"],1)
        self.assertEqual(r["fields"]["direct_bidder_accepted:dir_bid_comp_par_awarded"]["different"],1)
        self.assertFalse(r["merged"])
    def test_run_once(self):
        calls=[]
        def cap(*args):
            calls.append(args);return {"status":"denied"}
        self.assertEqual(run("db","quota",T,capture=cap)["status"],"denied")
        self.assertEqual(calls,[("db","quota","2026-12-05","2026-12-18")])
    def test_empty_overlap(self):
        r=compare({},{});self.assertEqual(r["common"],0);self.assertFalse(r["merged"])
