import unittest,tempfile
from outcome_science import *
from test_cot_science import row as fixture
def cr(day,available="2026-12-17T00:00:00Z",rev=0,net=10):
    r=list(fixture(rev=rev,net=net,available=available))
    r[2]=day+"T00:00:00Z";p=json.loads(r[-1]);p["report_date"]=day;r[-1]=json.dumps(p)
    return tuple(r)
def sample(t,mid=200000,spread=10,sid="a",reason="valid",br=False):
    return (t*SECOND,sid,reason,mid,spread,br,t*SECOND if reason=="valid" else None)
class OutcomeTests(unittest.TestCase):
    def test_schedule(self):
        for a,b in [("2026-12-14","2026-12-08"),("2026-12-16","2026-12-14"),("2026-12-21","2026-12-16")]:
            self.assertEqual(expected_previous(date.fromisoformat(a)),date.fromisoformat(b))
    def test_cot_transition(self):
        r=cot_v2([cr("2026-12-08"),cr("2026-12-14",net=16)],us("2026-12-17T01:00:00Z"))
        self.assertEqual(r["interval_days"],6);self.assertAlmostEqual(r["asset_delta_pp_per_day"],1)
    def test_missing_expected(self):
        self.assertIsNone(cot_v2([cr("2026-12-08"),cr("2026-12-16")],us("2026-12-17T01:00:00Z")))
    def test_due_report_missing(self):
        rows=[cr("2026-12-08"),cr("2026-12-14")]
        self.assertIsNotNone(cot_v2(rows,us("2026-12-18T20:29:00Z")))
        self.assertIsNone(cot_v2(rows,us("2026-12-18T20:31:00Z")))
    def test_entry_session_change(self):
        ss=[sample(2,sid="b")]
        self.assertEqual(outcome(ss,[x[0] for x in ss],0,1,3620*SECOND,feature_session="a")["status"],"entry_session_changed")
    def test_strict_available(self):
        self.assertIsNone(cot_v2([cr("2026-12-08"),cr("2026-12-14")],us("2026-12-17T00:00:00Z")))
    def test_future_revision(self):
        r=cot_v2([cr("2026-12-08"),cr("2026-12-14"),cr("2026-12-14",rev=1,available="2026-12-18T00:00:00Z")],us("2026-12-17T01:00:00Z"))
        self.assertEqual(r["revision"],0)
    def test_endpoint_strict(self):
        ss=[sample(t) for t in (1,2,3)]
        self.assertEqual(endpoint(ss,[s[0] for s in ss],SECOND,10*SECOND),(1,"ok"))
    def test_endpoint_tie(self):
        ss=[sample(t) for t in (2,2,3)]
        self.assertEqual(endpoint(ss,[s[0] for s in ss],SECOND,10*SECOND),(2,"ok"))
    def test_pending(self):
        self.assertEqual(endpoint([],[],SECOND,6*SECOND),(None,"pending"))
    def test_no_quote(self):
        self.assertEqual(endpoint([],[],SECOND,7*SECOND),(None,"no_valid_quote"))
    def test_path(self):
        ss=[sample(t,mid=200000+2*t) for t in range(2,3610)]
        r=outcome(ss,[s[0] for s in ss],0,1,3620*SECOND,True)
        self.assertEqual(r["status"],"ok");self.assertEqual(r["direction"],1)
        self.assertEqual(len(r["cost_scenarios"]),9)
        self.assertAlmostEqual(r["cost_scenarios"]["0.7/0.2"]["long_net_pips"],358)
    def test_no_values(self):
        ss=[sample(t) for t in range(2,3610)]
        r=outcome(ss,[s[0] for s in ss],0,1,3620*SECOND)
        self.assertEqual(r["status"],"ok");self.assertNotIn("direction",r)
    def test_reconnect(self):
        ss=[sample(t,sid="a" if t<100 else "b") for t in range(2,3610)]
        self.assertEqual(outcome(ss,[s[0] for s in ss],0,1,3620*SECOND)["status"],"path_session_or_break")
    def test_invalid(self):
        ss=[sample(t,reason="invalid" if t==100 else "valid") for t in range(2,3610)]
        self.assertEqual(outcome(ss,[s[0] for s in ss],0,1,3620*SECOND)["status"],"path_invalid")
    def test_gap(self):
        ss=[sample(2),sample(3603)]
        self.assertEqual(outcome(ss,[s[0] for s in ss],0,1,3620*SECOND)["status"],"path_coverage")
    def test_once(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"test.json";write_once(p,{"a":1})
            with self.assertRaises(FileExistsError):write_once(p,{"a":2})
            self.assertEqual(json.loads(p.read_text()),{"a":1})
            self.assertEqual(p.stat().st_mode&0o777,0o600)
    def test_capture_before_freeze(self):
        self.assertEqual(capture("/nonexistent",lambda:us("2026-12-17T00:00:00Z"))["status"],"outside_capture_window")
    def test_capture_late(self):
        self.assertEqual(capture("/nonexistent",lambda:us("2026-12-18T00:00:02Z"))["status"],"outside_capture_window")
if __name__=="__main__":unittest.main()
