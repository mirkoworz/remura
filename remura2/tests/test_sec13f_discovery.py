import json,tempfile,unittest
from pathlib import Path
from collectors.sec13f_discovery import parse,collect,plan
from engine.storage import Store
from engine.quota import QuotaManager
T="2026-12-18T07:46:00Z";CIK="102909"
def fixture():
    return {"cik":102909,"filings":{"recent":{"accessionNumber":["0000102909-26-002727","0000102909-26-000031"],"form":["13F-NT","13F-HR"],"reportDate":["2026-09-30","2025-12-31"],"filingDate":["2026-11-13","2026-01-29"],"primaryDocument":["xslForm13F_X02/primary_doc.xml"]*2}}}
def raw():return json.dumps(fixture()).encode()
class Discovery(unittest.TestCase):
    def test_notice(self):
        r=parse(CIK,raw(),T);self.assertEqual(r["0000102909-26-002727"][0],"13F-NT");self.assertEqual(len(r),2)
    def test_identity(self):
        with self.assertRaises(ValueError):parse("1067983",raw(),T)
    def test_columns(self):
        j=fixture();j["filings"]["recent"]["form"].pop()
        with self.assertRaises(ValueError):parse(CIK,json.dumps(j).encode(),T)
    def test_plan(self):
        self.assertEqual(len({plan("2026-12-"+str(d)+"T22:00:00Z") for d in range(14,18)}),4)
    def test_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=Store(p/"main");s.init();q=p/"q";q.write_text(json.dumps({"mode":"configured_live","live_providers":{"sec13f":{"daily_units":8,"window":"UTC calendar day"}}}))
            a=Store(p/"archive");quota=QuotaManager(s,q);f=lambda *args:raw()
            self.assertTrue(collect(a,quota,CIK,"fixture",transport=f,clock=lambda:T)["new_snapshot"])
            self.assertEqual(collect(a,quota,CIK,"fixture",transport=f,clock=lambda:T)["status"],"already_captured")
            self.assertFalse(collect(a,quota,CIK,"fixture",transport=f,clock=lambda:"2026-12-19T07:46:00Z")["new_snapshot"])
