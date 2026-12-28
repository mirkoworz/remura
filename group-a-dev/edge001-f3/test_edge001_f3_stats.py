"""Only synthetic fixtures; no ledger or service access."""
import unittest
from datetime import date, timedelta
from edge001_f3_stats import *

def dates(n):
    d=date(2030,1,7)
    a=[]
    while len(a)<n:
        if d.weekday()<5:a.append(d.isoformat())
        d+=timedelta(days=1)
    return tuple(a)

def fixture(n,kind="pass",confirmed=148):
    a=[]
    for j,d in enumerate(dates(n)):
        wiggle=(j%3-1)*.03
        if kind=="pass":
            high=Opportunity(True,"ok",1.+wiggle,.8+wiggle)
            low=Opportunity(False,"ok",-1.+wiggle,-1.2+wiggle)
        elif kind=="stop":
            high=Opportunity(True,"ok",-1.+wiggle,-1.2+wiggle)
            low=Opportunity(False,"ok",-1.+wiggle,-1.2+wiggle)
        elif kind=="stress_fail":
            high=Opportunity(True,"ok",1.+wiggle,-.1+wiggle)
            low=Opportunity(False,"ok",-1.+wiggle,-1.2+wiggle)
        elif kind=="volatile":
            p=(j%2*2-1)*100.
            high=Opportunity(True,"ok",p,p-.2)
            low=Opportunity(False,"ok",p,p-.2)
        elif kind=="degenerate":
            high=Opportunity(True,"ok",1.,.8)
            low=Opportunity(False,"ok",-1.,-1.2)
        else: raise ValueError(kind)
        a.append(Day(d,confirmed,(high,high,low,low,low)))
    return tuple(a)

def cal(days):return tuple(x.day for x in days)
def frozen():return planning(fixture(20),dates(20),integrity_ok=True)

class TestF3(unittest.TestCase):
    def test_paired(self):
        self.assertEqual(Opportunity(True,"ok",2,1).values("base"),(2,2,0))
        self.assertEqual(Opportunity(False,"ok",2,1).values("base"),(2,0,-2))
        self.assertEqual(Opportunity(False,"no_fill").values("base"),(0,0,0))
    def test_unknown(self):
        self.assertEqual(Opportunity(False,"entry_unknown").values("base"),(None,0,None))
        self.assertEqual(Opportunity(True,"exit_unknown").values("stress"),(None,None,None))
        self.assertEqual(Opportunity(True,"pending").values("base"),(None,None,None))
        with self.assertRaises(ValueError):Opportunity(True,"pending").values("base",0)
    def test_invalid(self):
        for args in [(1,"ok",1,0),(True,"ok",1,2),(True,"entry_unknown",0,0),
                     (True,"no_fill",0,0),(True,"ok",float("nan"),1)]:
            with self.assertRaises(ValueError):Opportunity(*args)
    def test_day_checks(self):
        with self.assertRaises(ValueError):Day("2030-01-05",148,())
        with self.assertRaises(ValueError):Day(dates(1)[0],0,(Opportunity(True,"no_fill"),))
    def test_calendar(self):
        d=fixture(2)
        with self.assertRaises(ValueError):validate_calendar(d,dates(3))
        with self.assertRaises(ValueError):validate_calendar(d[::-1],dates(2)[::-1])
    def test_ratio_common_denominator(self):
        d0,d1=dates(2)
        d=(Day(d0,148,(Opportunity(True,"ok",3,2),Opportunity(False,"ok",-3,-4),Opportunity(False,"no_fill"))),
           Day(d1,148,()))
        self.assertEqual(ratio(daily_totals(d,"base")),(0,1,1))
        self.assertEqual(census(d)["n"],3)
    def test_missing_sensitivity(self):
        d=(Day(dates(1)[0],148,(Opportunity(True,"entry_unknown"),Opportunity(False,"exit_unknown"))),)
        with self.assertRaises(ValueError):daily_totals(d,"base")
        s=missing_sensitivity(d,cal(d))
        self.assertEqual(s["base_20_adverse"],(0,-10,-10))
        self.assertEqual(s["stress_40_favorable"],(0,20,20))
    def test_lrv(self):
        self.assertEqual(lrv([3]*20),0)
        self.assertGreater(lrv([0,5]*10),0)
        self.assertEqual(conservative_rate([5]*20),5)
    def test_planning_ready(self):
        p=frozen()
        self.assertEqual(p["status"],"READY_FREEZE")
        self.assertEqual((p["D"],p["N_min"],p["high_min"],p["low_min"]),(60,300,120,180))
        self.assertNotIn("mean",p)
    def test_planning_volatile(self):
        p=planning(fixture(20,"volatile"),dates(20),integrity_ok=True)
        self.assertEqual(p["status"],"HOLD_FEASIBILITY")
        self.assertGreater(p["days_required"],120)
    def test_degenerate_not_infinite_power(self):
        self.assertEqual(planning(fixture(20,"degenerate"),dates(20),integrity_ok=True)["status"],"HOLD_FEASIBILITY")
    def test_planning_coverage(self):
        self.assertEqual(planning(fixture(20,confirmed=100),dates(20),integrity_ok=True)["status"],"HOLD_QUALITY")
    def test_planning_missing(self):
        ds=list(fixture(20))
        for i in range(6):
            ds[i]=Day(ds[i].day,148,(Opportunity(True,"entry_unknown"),)+ds[i].opps[1:])
        self.assertEqual(planning(ds,cal(ds),integrity_ok=True)["status"],"HOLD_MISSING")
    def test_planning_integrity(self):
        self.assertEqual(planning(fixture(20),dates(20),integrity_ok=False)["status"],"HOLD_INTEGRITY")
    def test_bootstrap_paired_reproducible(self):
        ts=daily_totals(fixture(20),"base")
        a=bootstrap(ts,5,reps=100);b=bootstrap(ts,5,reps=100)
        self.assertEqual(a,b)
        self.assertGreater(a["delta"]["lower"],.25)
    def test_block_indices(self):
        x=block_indices(13,5,Random(12))
        self.assertEqual(len(x),13)
        self.assertTrue(all(x[i+1]==(x[i]+1)%13 for i in range(12) if (i+1)%5))
    def test_bootstrap_denominator(self):
        with self.assertRaises(ValueError):bootstrap(((0,0,0,0),)*10,5,reps=100)
    def test_final_pass(self):
        ds=fixture(60)
        r=final_gate(ds,cal(ds),frozen(),integrity_ok=True,costs_ok=True)
        self.assertEqual(r["status"],"PASS_PAPER")
        self.assertTrue(r["leave_five"])
        self.assertEqual(r["census"]["n"],300)
    def test_final_stop(self):
        ds=fixture(60,"stop")
        self.assertEqual(final_gate(ds,cal(ds),frozen(),integrity_ok=True,costs_ok=True)["status"],"STOP_ECONOMIC")
    def test_stress_no_promotion(self):
        ds=fixture(60,"stress_fail")
        self.assertEqual(final_gate(ds,cal(ds),frozen(),integrity_ok=True,costs_ok=True)["status"],"HOLD_INCONCLUSIVE")
    def test_final_holds(self):
        ds=fixture(60)
        p=frozen()
        self.assertEqual(final_gate(ds[:-1],cal(ds[:-1]),p,integrity_ok=True,costs_ok=True)["status"],"HOLD_INSUFFICIENT")
        self.assertEqual(final_gate(ds,cal(ds),p,integrity_ok=True,costs_ok=False)["status"],"HOLD_COST_MAPPING")
        self.assertEqual(final_gate(ds,cal(ds),p,integrity_ok=False,costs_ok=True)["status"],"HOLD_INTEGRITY")
        a=Day(ds[0].day,148,(Opportunity(True,"exit_unknown"),)+ds[0].opps[1:])
        ds=(a,)+ds[1:]
        self.assertEqual(final_gate(ds,cal(ds),p,integrity_ok=True,costs_ok=True)["status"],"HOLD_MISSING")
    def test_anti_concentration(self):
        t=((1,0,1,1),)*5+((1,0,0,0),)*55
        self.assertFalse(robust_leave_five(t))
    def test_no_extension(self):
        ds=fixture(61)
        self.assertEqual(final_gate(ds,cal(ds),frozen(),integrity_ok=True,costs_ok=True)["status"],"HOLD_INSUFFICIENT")

if __name__=="__main__":unittest.main()
