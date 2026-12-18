import json,tempfile,unittest
from pathlib import Path
from collectors.nyfed_primary_dealers import SERIES,REGIME,catalog,normalize,collect,url
from engine.storage import Store
from engine.quota import QuotaManager
T="2026-12-18T06:10:00Z"
def pack(rows):return json.dumps({"pd":{"timeseries":rows}}).encode()
META=pack([{"seriesbreak":REGIME,"keyid":k,"description":"Definition "+k} for k in SERIES])
def fixture():return [{"keyid":k,"asofdate":"2026-12-09","value":"-10" if i==0 else "123"} for i,k in enumerate(SERIES)]
class PrimaryDealers(unittest.TestCase):
    def test_normalize(self):
        r=fixture();r[1]["value"]="*"
        out=normalize(pack(r),catalog(META),T)
        self.assertEqual(len(out),20);self.assertEqual(out[SERIES[0],"2026-12-09"][1],"-10");self.assertIsNone(out[SERIES[1],"2026-12-09"][1])
    def test_duplicate(self):
        r=fixture()
        with self.assertRaises(ValueError):normalize(pack(r+r[:1]),catalog(META),T)
    def test_regime(self):
        r=fixture();r[0]["asofdate"]="2024-07-02"
        with self.assertRaises(ValueError):normalize(pack(r),catalog(META),T)
    def test_coverage(self):
        with self.assertRaises(ValueError):normalize(pack(fixture()[1:]),catalog(META),T)
    def test_unknown_value(self):
        r=fixture();r[0]["value"]="unknown"
        with self.assertRaises(ValueError):normalize(pack(r),catalog(META),T)
    def test_catalog(self):
        with self.assertRaises(ValueError):catalog(pack([]))
    def test_quota_idempotence(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=Store(p/"main");s.init();q=p/"q";q.write_text(json.dumps({"mode":"configured_live","live_providers":{"nyfed_pd":{"daily_units":8,"window":"UTC calendar day"}}}))
            a=Store(p/"archive");quota=QuotaManager(s,q);f=lambda:pack(fixture())
            self.assertEqual(collect(a,quota,META,transport=f,clock=lambda:T)["rows"],20)
            self.assertEqual(collect(a,quota,META,transport=f,clock=lambda:T)["status"],"already_captured")
    def test_url(self):self.assertIn("/get/SBN2024/timeseries/",url())
