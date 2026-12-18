import tempfile,json,unittest
from pathlib import Path
from collectors.treasury_tic import TABLES,TITLES,normalize,collect
from engine.storage import Store
from engine.quota import QuotaManager
T="2026-12-18T06:00:00Z"
def fixture(n=1,period="2020-01",code="99996",val="n.a.",extra=""):
    lines=[TITLES[n],"subtitle","sign","Millions of dollars","link","","group","label","\t".join(("country","country_code","date")+TABLES[n]),"\t".join(("Grand Total",code,period)+tuple([val]*len(TABLES[n]))),"","Notes:",extra]
    return "\n".join(lines).encode()
class TIC(unittest.TestCase):
    def test_tables(self):
        for n in TABLES:
            r=normalize(n,fixture(n),T);self.assertEqual(len(r),1);self.assertTrue(all(v is None for v in next(iter(r.values()))[1].values()))
    def test_signed(self):
        r=normalize(1,fixture(val="-12"),T);self.assertEqual(next(iter(r.values()))[1][TABLES[1][0]],"-12")
    def test_schema(self):
        with self.assertRaises(ValueError):normalize(1,fixture(2),T)
    def test_unknown(self):
        with self.assertRaises(ValueError):normalize(1,fixture(val="*"),T)
    def test_grand(self):
        with self.assertRaises(ValueError):normalize(1,fixture(code="10189"),T)
    def test_period(self):
        with self.assertRaises(ValueError):normalize(1,fixture(period="2027-01"),T)
    def test_footer(self):
        with self.assertRaises(ValueError):normalize(1,fixture(extra="\t".join(("Grand Total","99996","2020-01")+tuple(["1"]*len(TABLES[1])))),T)
    def test_dedup(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=Store(p/"main");s.init();q=p/"q";q.write_text(json.dumps({"mode":"configured_live","live_providers":{"treasury_tic":{"daily_units":6,"window":"UTC calendar day"}}}))
            a=Store(p/"archive");quota=QuotaManager(s,q);f=lambda n:fixture(n)
            self.assertTrue(collect(a,quota,1,transport=f,clock=lambda:T)["new_snapshot"])
            self.assertEqual(collect(a,quota,1,transport=f,clock=lambda:T)["status"],"already_captured")
            self.assertFalse(collect(a,quota,1,transport=f,clock=lambda:"2026-12-19T06:00:00Z")["new_snapshot"])
            with a.connect() as c:
                self.assertEqual(c.execute("SELECT count(*) FROM tic_snapshots").fetchone()[0],1)
                self.assertEqual(c.execute("SELECT count(*) FROM tic_receipts").fetchone()[0],2)
