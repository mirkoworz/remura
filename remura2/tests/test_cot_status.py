import unittest,tempfile,json
from pathlib import Path
from datetime import datetime,date
from engine.storage import Store
from engine.cot_status import snapshot,expectation,schedule,write_atomic
DATES=[date(2026,12,16),date(2026,12,18),date(2027,1,4)]
def dt(s):return datetime.fromisoformat(s)
class TestCotStatus(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.s=Store(self.root/"db.sqlite");self.s.init()
    def tearDown(self):self.tmp.cleanup()
    def add(self,event="2026-12-08",received="2026-12-15T12:00:00+00:00",rev=0,synthetic=False,n=20):
        p={"market_name":"EUR FX","open_interest":100,"positions":{"asset_mgr_positions_long":n,"asset_mgr_positions_short":5,"lev_money_positions_long":10,"lev_money_positions_short":7}}
        self.s.observe("cftc","099741","cot_tff",event+"T00:00:00Z",received,received,p,revision=rev,synthetic=synthetic)
    def snap(self,t="2026-12-15T14:00:00+00:00"):return snapshot(self.s.path,DATES,dt(t))
    def test_baseline(self):
        self.add();r=self.snap();self.assertEqual(r["expected_report_date"],"2026-12-08");self.assertEqual(r["counts"]["up_to_expected"],1);self.assertEqual(r["counts"]["missing"],13)
    def test_before_due(self):
        self.add();self.assertEqual(self.snap("2026-12-16T21:24:59+00:00")["expected_report_date"],"2026-12-08")
    def test_late(self):
        self.add();r=self.snap("2026-12-16T21:26:00+00:00");self.assertEqual(r["expected_report_date"],"2026-12-14");self.assertEqual(r["counts"]["late_or_missing"],1)
    def test_holiday(self):
        self.assertIsNone(expectation(DATES,dt("2027-01-05T00:00:00+00:00"))[1])
    def test_outside_calendar(self):
        self.assertIsNone(expectation(DATES,dt("2027-02-01T00:00:00+00:00"))[1])
    def test_synthetic_excluded(self):
        self.add(synthetic=True);self.assertEqual(self.snap()["counts"]["missing"],14)
    def test_revision_and_change(self):
        self.add(event="2026-12-01",n=10);self.add(n=20);self.add(rev=1,n=25,received="2026-12-15T13:00:00+00:00")
        m=next(x for x in self.snap()["markets"] if x["contract_code"]=="099741")
        self.assertEqual(m["revision"],1);self.assertEqual(m["net_change"]["first_net"],15)
    def test_no_future_capture(self):
        self.add(received="2026-12-15T15:00:00+00:00");self.assertEqual(self.snap()["counts"]["missing"],14)
    def test_write(self):
        p=self.root/"status.json";write_atomic(p,self.snap());self.assertEqual(json.loads(p.read_text())["schema"],"remura-cot-status-v1")
    def test_schedule_parse(self):
        p=self.root/"timer";p.write_text("OnCalendar=2026-12-16,18 22:10:00 Europe/Rome\n")
        self.assertEqual(schedule(p),DATES[:2])
