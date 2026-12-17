import unittest,json,tempfile
from pathlib import Path
from collectors.treasury_auctions import normalize,collect,FIELDS,Reject
from engine.storage import Store
from engine.quota import QuotaManager
A="2026-01-01";B="2026-12-17";T="2026-12-17T22:00:00Z"
def fixture(**kw):
    r=dict.fromkeys(FIELDS,"null");r.update(cusip="912797RF6",auction_date="2026-12-16",security_type="Bill",security_term="4-Week",comp_accepted="100",total_accepted="120",primary_dealer_accepted="20",direct_bidder_accepted="30",indirect_bidder_accepted="50");r.update(kw)
    return json.dumps({"data":[r],"meta":{"total-count":1,"total-pages":1}}).encode()
class Auctions(unittest.TestCase):
    def test_reconcile(self):self.assertEqual(next(iter(normalize(fixture(),A,B).values()))["quality_flags"],[])
    def test_mismatch(self):self.assertIn("competitive_allotment_mismatch",next(iter(normalize(fixture(indirect_bidder_accepted="49"),A,B).values()))["quality_flags"])
    def test_missing(self):self.assertIn("bidder_breakdown_missing",next(iter(normalize(fixture(direct_bidder_accepted="null"),A,B).values()))["quality_flags"])
    def test_scope(self):
        with self.assertRaises(Reject):normalize(fixture(auction_date="2025-01-01"),A,B)
    def test_pagination(self):
        j=json.loads(fixture());j["meta"]["total-pages"]=2
        with self.assertRaises(Reject):normalize(json.dumps(j).encode(),A,B)
    def test_collect(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=Store(p/"main");s.init();q=p/"q";q.write_text(json.dumps({"mode":"configured_live","live_providers":{"treasury":{"daily_units":6,"window":"UTC calendar day"}}}))
            db=Store(p/"auctions");quota=QuotaManager(s,q);f=lambda *a:fixture()
            self.assertEqual(collect(db,quota,A,B,transport=f,clock=lambda:T)["rows"],1)
            self.assertEqual(collect(db,quota,A,B,transport=f,clock=lambda:T)["status"],"already_captured")