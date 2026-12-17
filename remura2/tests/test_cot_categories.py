import tempfile,unittest,json
from pathlib import Path
from collectors.cot_categories import GROUPS,SCOPE,normalize,persist,collect,url
from engine.storage import Store
from engine.quota import QuotaManager
A="2026-10-20";B="2026-12-18";T="2026-12-17T19:00:00Z"
def fixture(d="tff"):
    groups=GROUPS[d];p={f:"10" for fs in groups.values() for f in fs}
    total=sum(len(fs)==3 for k,fs in groups.items() if k!="nonreportables")*10+(len(groups)-1)*10
    return dict(p,report_date_as_yyyy_mm_dd="2026-12-14T00:00:00.000",cftc_contract_market_code=SCOPE[d][0],market_and_exchange_names="TEST",open_interest_all=str(total+10),tot_rept_positions_long_all=str(total),tot_rept_positions_short_all=str(total))
class Categories(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        p=Path(self.t.name);self.s=Store(p/"db");self.s.init()
        q=p/"quota.json";q.write_text(json.dumps({"mode":"configured_live","live_providers":{"cftc":{"daily_units":8,"window":"UTC calendar day"}}}));self.q=QuotaManager(self.s,q)
    def test_all_groups(self):
        for d in GROUPS:
            _,rows=normalize(d,[fixture(d)],A,B,T);p=next(iter(rows.values()))
            self.assertEqual(p["quality_flags"],[]);self.assertEqual(len(p["categories"]),len(GROUPS[d]))
    def test_missing(self):
        r=fixture();r.pop("dealer_positions_long_all")
        with self.assertRaises(KeyError):normalize("tff",[r],A,B,T)
    def test_duplicate(self):
        r=fixture()
        with self.assertRaises(ValueError):normalize("tff",[r,r],A,B,T)
    def test_reconciliation_flag(self):
        r=fixture();r["dealer_positions_long_all"]="11"
        _,rows=normalize("tff",[r],A,B,T);self.assertEqual(next(iter(rows.values()))["quality_flags"],["open_interest_mismatch"])
    def test_revisions(self):
        r=fixture();self.assertEqual(persist(self.s,"tff",[r],A,B,T,"a"*64)["inserted"],1)
        self.assertEqual(persist(self.s,"tff",[r],A,B,"2026-12-17T19:01:00Z","b"*64)["unchanged"],1)
        r["dealer_positions_long_all"]="11"
        self.assertEqual(persist(self.s,"tff",[r],A,B,"2026-12-17T19:02:00Z","c"*64)["inserted"],1)
        self.assertEqual(self.s.as_of("cftc","cot_tff",T,synthetic=False),[])
        self.assertEqual(len(self.s.as_of("cftc","cot_categories_tff_v1",T,synthetic=False)),1)
    def test_quota(self):
        f=lambda *a:([fixture()],"a"*64)
        self.assertEqual(collect(self.s,self.q,"tff",A,B,transport=f,clock=lambda:T)["status"],"ok")
        self.assertEqual(collect(self.s,self.q,"tff",A,B,transport=f,clock=lambda:T)["status"],"duplicate")
    def test_query(self):self.assertIn("6dca-aqww",url("legacy",A,B,T))