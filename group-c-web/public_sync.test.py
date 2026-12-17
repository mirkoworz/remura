import copy, json, unittest, sys
from pathlib import Path
from datetime import date, timedelta
sys.path.insert(0,str(Path(__file__).resolve().parent))
from prepare_public_sync import merge_cot, read, ROOT, EXPORTS
from prepare_public_fx import project
class SyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old=read(ROOT/"cot-public.json",5000000)
        cls.status=read(EXPORTS/"cot-status-v1.json",1000000)
    def clone(self):return copy.deepcopy(self.status)
    def reject(self,fn):
        s=self.clone();fn(s)
        with self.assertRaises((ValueError,KeyError,TypeError)):merge_cot(self.old,s)
    def test_real(self):
        d,n=merge_cot(self.old,self.status)
        self.assertEqual(len(d["rows"]),len(self.old["rows"]));self.assertEqual(n,0)
        self.assertEqual(d["status"]["generated_at"],self.status["generated_at"])
        self.assertEqual(d["generated_at"],self.old["generated_at"])
    def test_idempotence(self):
        d,n=merge_cot(self.old,self.status);self.assertEqual(merge_cot(d,self.status),(d,0))
    def test_duplicate(self):self.reject(lambda s:s["markets"].append(s["markets"][0]))
    def test_missing_market(self):self.reject(lambda s:s["markets"].pop())
    def test_missing_history(self):self.reject(lambda s:s["markets"][0].update(state="missing"))
    def test_regression(self):self.reject(lambda s:s["markets"][0].update(report_date="2026-01-01"))
    def test_same_revision_changed(self):self.reject(lambda s:s["markets"][0].update(open_interest=s["markets"][0]["open_interest"]+1))
    def test_gap(self):self.reject(lambda s:s["markets"][0].update(report_date="2026-12-09",previous_report_date="2026-12-01"))
    def test_older_export(self):self.reject(lambda s:s.update(generated_at="2025-01-01T00:00:00Z"))
    def test_future_observation(self):self.reject(lambda s:s["markets"][0].update(first_observed_at="2027-01-01T00:00:00Z"))
    def test_bad_positions(self):self.reject(lambda s:s["markets"][0]["positions"].update(asset_mgr_positions_long=-1))
    def test_extra_fields_removed(self):
        s=self.clone();s["private_example"]="NOT PUBLIC";s["markets"][0]["private_example"]="NOT PUBLIC"
        d,_=merge_cot(self.old,s);self.assertNotIn("private_example",json.dumps(d))
    def test_revision_fixture(self):
        s=self.clone();m=s["markets"][0];m["revision"]+=1;m["open_interest"]+=1
        d,n=merge_cot(self.old,s);self.assertEqual(n,1);self.assertEqual(len(d["rows"]),len(self.old["rows"]))
        self.assertEqual(merge_cot(d,s),(d,0))
    def test_append_fixture(self):
        s=self.clone();m=s["markets"][0];m.update(previous_report_date=m["report_date"],report_date=(date.fromisoformat(m["report_date"])+timedelta(days=1)).isoformat())
        d,n=merge_cot(self.old,s);self.assertEqual(n,1);self.assertEqual(len(d["rows"]),len(self.old["rows"])+1)
    def test_fx_real(self):
        d=project(read(EXPORTS/"fx-reference-v1.json",1000000));self.assertEqual(len(d["pairs"]),7);self.assertTrue(all(p["history"] for p in d["pairs"]))
if __name__=="__main__":unittest.main()
