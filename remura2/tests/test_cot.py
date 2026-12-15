import unittest,tempfile,json
from pathlib import Path
from engine.storage import Store
from engine.quota import QuotaManager
from collectors.cot import DATASETS,collect_fixture,latest_as_of
T="2026-12-15T12:00:00Z"
U="2026-12-15T13:00:00Z"
def fixture(dataset="tff",code="099741",n=20):
    fields=DATASETS[dataset][1]
    return {"report_date_as_yyyy_mm_dd":"2026-12-09T00:00:00.000",
            "cftc_contract_market_code":code,"open_interest_all":"100",
            **{f:str(n) for f in fields}}
class TestCot(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.s=Store(self.root/"test.sqlite");self.s.init()
        self.conf=self.root/"q.json"
        self.conf.write_text(json.dumps({"mode":"synthetic_only","providers":{"synthetic":{"daily_units":5,"window":"UTC calendar day"}}}))
        self.q=QuotaManager(self.s,self.conf)
    def tearDown(self): self.tmp.cleanup()
    def run_fixture(self,rows,rid="a",now=T,dataset="tff"):
        return collect_fixture(self.s,self.q,dataset,rid,lambda _:rows,now)
    def test_tff(self):
        self.assertEqual(self.run_fixture([fixture()])["inserted"],1)
    def test_disagg(self):
        self.assertEqual(self.run_fixture([fixture("disagg","088691")],dataset="disagg")["inserted"],1)
    def test_no_lookahead(self):
        self.run_fixture([fixture()])
        self.assertEqual(latest_as_of(self.s,"tff","2026-12-15T11:59:59Z"),[])
        self.assertEqual(len(latest_as_of(self.s,"tff",T)),1)
    def test_revision(self):
        self.run_fixture([fixture()])
        self.run_fixture([fixture(n=30)],"b",U)
        self.assertEqual(latest_as_of(self.s,"tff",T)[0][3],0)
        self.assertEqual(latest_as_of(self.s,"tff",U)[0][3],1)
        self.assertEqual(len(self.s.as_of("cftc_fixture","cot_tff",U)),2)
    def test_unchanged(self):
        self.run_fixture([fixture()])
        self.assertEqual(self.run_fixture([fixture()],"b",U)["unchanged"],1)
    def test_duplicate_request(self):
        self.run_fixture([fixture()])
        self.assertEqual(collect_fixture(self.s,self.q,"tff","a",lambda _:self.fail("fetch called"),T)["status"],"duplicate")
    def test_budget(self):
        for i in range(5): self.run_fixture([fixture()],str(i))
        self.assertEqual(collect_fixture(self.s,self.q,"tff","extra",lambda _:self.fail("fetch called"),T)["status"],"denied")
    def test_conflict(self):
        with self.assertRaises(ValueError): self.run_fixture([fixture(),fixture(n=30)])
        self.assertEqual(latest_as_of(self.s,"tff",T),[])
    def test_bad_position(self):
        with self.assertRaises(ValueError): self.run_fixture([fixture(n=101)])
    def test_future_date(self):
        row=fixture();row["report_date_as_yyyy_mm_dd"]="2026-12-16"
        with self.assertRaises(ValueError): self.run_fixture([row])
    def test_atomic_batch(self):
        self.run_fixture([fixture(code="999999")],now=U)
        with self.assertRaises(ValueError): self.run_fixture([fixture(),fixture(code="999999",n=30)],"b",T)
        self.assertEqual(len(latest_as_of(self.s,"tff",U)),1)
    def test_synthetic_only(self):
        self.run_fixture([fixture()])
        self.assertEqual(self.s.as_of("cftc_fixture","cot_tff",T,synthetic=False),[])
