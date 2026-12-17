import json,unittest
from collectors.treasury_auctions_updated import normalize,FIELDS,Reject
A="2026-10-23";B="2026-12-17"
def fixture(**kw):
    r=dict.fromkeys(FIELDS,"null");r.update(cusip="912797RF6",comp_auction_close_date=B,grand_total_par_awarded="120",prim_deal_comp_par_awarded="20",dir_bid_comp_par_awarded="30",indir_bid_comp_par_awarded="50");r.update(kw)
    return json.dumps({"data":[r],"meta":{"total-count":1,"total-pages":1}}).encode()
class Updated(unittest.TestCase):
    def test_native(self):
        p=next(iter(normalize(fixture(),A,B).values()))
        self.assertEqual(p["quality_flags"],[]);self.assertEqual(p["prim_deal_comp_par_awarded"],"20")
        self.assertNotIn("primary_dealer_accepted",p)
    def test_missing(self):
        self.assertIn("bidder_breakdown_missing",next(iter(normalize(fixture(dir_bid_comp_par_awarded="null"),A,B).values()))["quality_flags"])
    def test_scope(self):
        with self.assertRaises(Reject):normalize(fixture(comp_auction_close_date="2026-10-22"),A,B)