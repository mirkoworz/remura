import unittest,tempfile,json
from pathlib import Path
from urllib.error import HTTPError
from email.message import Message
from engine.storage import Store
from engine.quota import QuotaManager
from collectors.cot_live import collect,build_url,DATASETS
T="2026-12-15T12:00:00Z"
U="2026-12-15T13:00:00Z"
def fixture(n=20,code="099741"):
    return {"report_date_as_yyyy_mm_dd":"2026-12-08T00:00:00.000","cftc_contract_market_code":code,
            "market_and_exchange_names":"TEST MARKET","open_interest_all":"100",
            **{f:str(n) for f in DATASETS["tff"][1]}}
class TestLive(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.p=Path(self.tmp.name);self.s=Store(self.p/"test.sqlite");self.s.init()
        self.cfg=self.p/"q.json"
        self.cfg.write_text(json.dumps({"mode":"configured_live","providers":{},"live_providers":{"cftc":{"daily_units":3,"window":"UTC calendar day"}}}))
        self.q=QuotaManager(self.s,self.cfg)
    def tearDown(self): self.tmp.cleanup()
    def run_fake(self,rows,rid="one",time=T):
        return collect(self.s,self.q,"tff",rid,fetch=lambda *_:(rows,"a"*64),clock=lambda:time)
    def test_ingest_real_flag_in_test_db(self):
        self.assertEqual(self.run_fake([fixture()])["inserted"],1)
        self.assertEqual(len(self.s.as_of("cftc","cot_tff",T,synthetic=False)),1)
        self.assertEqual(self.s.as_of("cftc","cot_tff",T,synthetic=True),[])
    def test_revision(self):
        self.run_fake([fixture()]);self.run_fake([fixture(25)],"two",U)
        self.assertEqual(len(self.s.as_of("cftc","cot_tff",T,synthetic=False)),1)
        self.assertEqual(len(self.s.as_of("cftc","cot_tff",U,synthetic=False)),2)
    def test_unchanged(self):
        self.run_fake([fixture()])
        self.assertEqual(self.run_fake([fixture()],"two",U)["unchanged"],1)
    def test_duplicate(self):
        self.run_fake([fixture()])
        self.assertEqual(collect(self.s,self.q,"tff","one",fetch=lambda *_:self.fail("network"),clock=lambda:T)["status"],"duplicate")
    def test_budget(self):
        for i in range(3):self.run_fake([fixture()],str(i))
        self.assertEqual(collect(self.s,self.q,"tff","extra",fetch=lambda *_:self.fail("network"),clock=lambda:T)["status"],"denied")
    def test_wrong_code(self):
        with self.assertRaises(ValueError):self.run_fake([fixture(code="000000")])
    def test_429(self):
        def error(*_):raise HTTPError("https://publicreporting.cftc.gov",429,"limited",Message(),None)
        self.assertEqual(collect(self.s,self.q,"tff","x",fetch=error,clock=lambda:T)["http_status"],429)
    def test_url(self):
        self.assertTrue(build_url("tff",T).startswith("https://publicreporting.cftc.gov/resource/gpe5-46if.json?"))
    def test_disabled(self):
        self.cfg.write_text(json.dumps({"mode":"synthetic_only","providers":{}}))
        with self.assertRaises(ValueError):self.run_fake([fixture()])
