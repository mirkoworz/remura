import unittest
from collectors.eia_weekly import plan,run
from collectors.eia_energy import Reject
T="2026-12-18T19:30:00Z"
class Weekly(unittest.TestCase):
    def test_plan(self):
        rows=plan(T);self.assertEqual(len(rows),14)
        self.assertEqual(len({x[0] for x in rows}),14)
        self.assertTrue(all(x[1]=="2025-11-14" and x[2]=="2026-12-18" for x in rows))
    def test_complete(self):
        self.assertTrue(run(None,None,"fixture",T,capture=lambda *a:{"status":"ok","rows":57})["complete"])
    def test_rate_limit(self):
        def f(*a):raise Reject("http_429")
        r=run(None,None,"fixture",T,capture=f);self.assertFalse(r["complete"]);self.assertEqual(len(r["results"]),1)
    def test_quota(self):
        r=run(None,None,"fixture",T,capture=lambda *a:{"status":"denied"});self.assertFalse(r["complete"]);self.assertEqual(len(r["results"]),1)
    def test_validation(self):
        def f(*a):raise Reject("source identity")
        r=run(None,None,"fixture",T,capture=f);self.assertFalse(r["complete"]);self.assertEqual(len(r["results"]),14)