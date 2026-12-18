import unittest
from collectors.fred_daily import plan,run
T="2026-12-18T07:15:00Z"
class FredDaily(unittest.TestCase):
    def test_plan(self):
        rows=plan(T);self.assertEqual(len(rows),21)
        self.assertEqual(len({x[0] for x in rows}),21)
        self.assertTrue(all(x[-1]=="2026-12-17" and x[-2]==x[-1] for x in rows))
        self.assertEqual(next(x for x in rows if x[0]=="DFF")[1],"2026-09-19")
    def test_monthly_period_start(self):
        self.assertEqual(next(x for x in plan(T) if x[0]=="CPIAUCSL")[1],"2024-12-01")
    def test_chicago_day(self):
        self.assertEqual(plan("2026-12-18T00:30:00Z")[0][-1],"2026-12-16")
    def test_success(self):
        calls=[]
        def cap(*args):
            calls.append(args[3]);return {"status":"ok","rows":3,"missing":0}
        r=run(None,None,"fixture",T,capture=cap)
        self.assertTrue(r["complete"]);self.assertEqual(len(calls),21)
    def test_rate_limit(self):
        from collectors.fred_macro import Reject
        def cap(*args):raise Reject("http_429")
        r=run(None,None,"fixture",T,capture=cap)
        self.assertFalse(r["complete"]);self.assertEqual(len(r["results"]),1)
    def test_denied(self):
        r=run(None,None,"fixture",T,capture=lambda *a:{"status":"denied"})
        self.assertFalse(r["complete"]);self.assertEqual(len(r["results"]),1)
