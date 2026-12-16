import unittest,tempfile,sqlite3,json
from cot_science import *
BASE=date(2026,1,6)
CUT="2026-12-16T12:00:00+00:00"
def row(n=0,rev=0,net=10,oi=100,available="2026-12-15T14:00:00+00:00",received=None,series="cot_tff",code="099741"):
    day=(BASE+timedelta(days=n*7)).isoformat()
    fields={}
    for cat in ACTIVE[series]:
        a,b=SPECS[series][1][cat];fields[a]=50+net;fields[b]=50
    p={"dataset_id":SPECS[series][0],"report_date":day,"availability_basis":"first_observed_public_api",
       "open_interest":oi,"positions":fields,"market_name":"fixture"}
    return code,series,day+"T00:00:00+00:00",available,received or available,rev,json.dumps(p)
def calc(rows,cut=CUT):
    groups=select_asof(rows,cut)
    return [features(v,cut) for v in groups.values()]
class CotTests(unittest.TestCase):
    def test_before_capture(self):self.assertEqual(calc([row()],"2026-12-14T00:00:00Z"),[])
    def test_received_gate(self):
        self.assertEqual(calc([row(received="2026-12-17T00:00:00Z")]),[])
    def test_future_revision(self):
        a,b=row(),row(rev=1,net=20,available="2026-12-17T00:00:00Z")
        self.assertEqual(calc([b,a])[0]["revision"],0)
    def test_latest_revision(self):self.assertEqual(calc([row(rev=1),row()])[0]["revision"],1)
    def test_distinct_reports(self):self.assertEqual(calc([row(),row(rev=1),row(n=1)])[0]["reports"],2)
    def test_weekly(self):
        r=calc([row(),row(n=1,net=20,oi=200)])[0]
        self.assertEqual(r["categories"]["asset_manager"]["delta_net"],10)
        self.assertEqual(r["delta_oi"],100)
        self.assertAlmostEqual(r["categories"]["asset_manager"]["delta_net_oi_pp"],0)
    def test_gap(self):
        r=calc([row(),row(n=2)])[0]
        self.assertIsNone(r["delta_oi"]);self.assertFalse(r["weekly_comparison"])
    def test_missing(self):
        r=calc([row()])[0]
        self.assertEqual(r["categories"]["dealer"]["status"],"not_collected")
        self.assertEqual(r["legacy_status"],"not_collected")
    def test_disagg(self):
        r=calc([row(series="cot_disagg")])[0]
        self.assertIn("managed_money",r["categories"]);self.assertNotIn("asset_manager",r["categories"])
    def test_small_history(self):
        self.assertIsNone(calc([row(n=n) for n in range(8)])[0]["categories"]["asset_manager"]["percentile_26"])
    def test_percentile_ties(self):
        self.assertEqual(calc([row(n=n) for n in range(27)])[0]["categories"]["asset_manager"]["percentile_26"],50)
    def test_percentile_gap(self):
        self.assertIsNone(calc([row(n=n) for n in range(28) if n!=10])[0]["categories"]["asset_manager"]["percentile_26"])
    def test_bad_oi(self):
        with self.assertRaises(ValueError):calc([row(oi=0)])
    def test_bad_positions(self):
        with self.assertRaises(ValueError):calc([row(net=99)])
    def test_bad_time(self):
        with self.assertRaises(ValueError):calc([row(available="2025-01-01T00:00:00Z")])
    def test_naive(self):
        with self.assertRaises(ValueError):calc([row()],"2026-12-16T12:00:00")
    def test_cross_market(self):
        self.assertEqual(len(calc([row(),row(code="123456")])),2)
    def test_future_payload_not_parsed(self):
        r=list(row(available="2027-01-01T00:00:00Z"));r[-1]="bad"
        self.assertEqual(calc([tuple(r)]),[])
    def test_readonly_and_synthetic(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"test.sqlite"
            c=sqlite3.connect(p);c.execute("CREATE TABLE observations(source,instrument,series,event_at,available_at,received_at,revision,payload,synthetic)")
            c.executemany("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?)",[("cftc",*row(),0),("cftc",*row(code="123456"),1)])
            c.commit();c.close()
            before=p.read_bytes()
            self.assertEqual(report(p,CUT)["eligible_market_count"],1)
            self.assertEqual(before,p.read_bytes())
if __name__=="__main__":unittest.main()
