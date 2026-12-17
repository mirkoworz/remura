import json,tempfile,unittest
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from engine.storage import Store
from engine.quota import QuotaManager
from collectors.cot_history import url,collect,validate_rows,window
from collectors.cot import DATASETS
AT="2026-12-17T16:00:00+00:00"
A="2022-01-01";B="2026-10-20"
def row():
    return dict(report_date_as_yyyy_mm_dd="2022-01-04T00:00:00",cftc_contract_market_code="099741",open_interest_all="100",market_and_exchange_names="TEST",**{k:"10" for k in DATASETS["tff"][1]})
class History(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        p=Path(self.t.name);self.s=Store(p/"test.sqlite");self.s.init()
        q=p/"quota.json";q.write_text(json.dumps({"mode":"configured_live","live_providers":{"cftc":{"daily_units":8,"window":"UTC calendar day"}}}))
        self.q=QuotaManager(self.s,q)
    def test_url(self):
        q=parse_qs(urlparse(url("tff",A,B,AT)).query)
        self.assertIn("2022-01-01",q["$where"][0]);self.assertIn(" < '2026-10-20",q["$where"][0])
    def test_range(self):
        with self.assertRaises(ValueError):window("2006-01-01",B,AT)
        with self.assertRaises(ValueError):window("2010-01-01",B,AT)
    def test_outside(self):
        with self.assertRaises(ValueError):validate_rows("tff",[row()],"2023-01-01",B)
    def test_truncation(self):
        with self.assertRaises(ValueError):validate_rows("tff",[row()]*3000,A,B)
    def test_first_observed_and_quota(self):
        def f(*a):return [row()],"a"*64
        r=collect(self.s,self.q,"tff",A,B,transport=f,clock=lambda:AT)
        self.assertEqual(r["inserted"],1)
        self.assertEqual(self.s.as_of("cftc","cot_tff","2023-01-01T00:00:00Z",synthetic=False),[])
        self.assertEqual(len(self.s.as_of("cftc","cot_tff",AT,synthetic=False)),1)
        self.assertEqual(collect(self.s,self.q,"tff",A,B,transport=f,clock=lambda:AT)["status"],"duplicate")
    def test_scope(self):
        r=row();r["cftc_contract_market_code"]="ABCDEF"
        with self.assertRaises(ValueError):validate_rows("tff",[r],A,B)