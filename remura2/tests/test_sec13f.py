import tempfile,json,unittest
from pathlib import Path
from collectors.sec13f import FILINGS,parse,collect,validate_contact,urls
from engine.storage import Store
from engine.quota import QuotaManager
F=FILINGS["berkshire"];T="2026-12-18T07:40:00Z"
C=b"""<edgarSubmission xmlns="http://www.sec.gov/edgar/thirteenffiler"><headerData><submissionType>13F-HR</submissionType><filerInfo><filer><credentials><cik>0001067983</cik></credentials></filer><periodOfReport>09-30-2026</periodOfReport></filerInfo></headerData><formData><coverPage><reportCalendarOrQuarter>09-30-2026</reportCalendarOrQuarter></coverPage><summaryPage><tableEntryTotal>1</tableEntryTotal><tableValueTotal>1000</tableValueTotal></summaryPage></formData></edgarSubmission>"""
H=b"""<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable"><infoTable><nameOfIssuer>FIXTURE</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>123456789</cusip><value>1000</value><shrsOrPrnAmt><sshPrnamt>10</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt><investmentDiscretion>SOLE</investmentDiscretion><votingAuthority><Sole>10</Sole><Shared>0</Shared><None>0</None></votingAuthority></infoTable></informationTable>"""
class SEC(unittest.TestCase):
    def test_parse(self):
        r=parse(F,C,H);self.assertEqual(r[:6],("13F-HR",None,None,1,"1000",[]));self.assertEqual(r[6][0]["shares_or_principal"],"10")
    def test_total(self):
        self.assertIn("value_total_mismatch",parse(F,C,H.replace(b"<value>1000",b"<value>999"))[5])
    def test_amendment(self):
        c=C.replace(b"13F-HR",b"13F-HR/A").replace(b"</coverPage>",b"<isAmendment>true</isAmendment><amendmentNo>1</amendmentNo><amendmentInfo><amendmentType>RESTATEMENT</amendmentType></amendmentInfo></coverPage>")
        self.assertEqual(parse(F,c,H)[1:3],("RESTATEMENT","1"))
    def test_identity(self):
        with self.assertRaises(ValueError):parse(F,C.replace(b"0001067983",b"0000000001"),H)
    def test_period_mismatch(self):
        with self.assertRaises(ValueError):parse(F,C.replace(b"<reportCalendarOrQuarter>09-30-2026",b"<reportCalendarOrQuarter>06-30-2026"),H)
    def test_count(self):
        with self.assertRaises(ValueError):parse(F,C.replace(b"EntryTotal>1",b"EntryTotal>2"),H)
    def test_dtd(self):
        with self.assertRaises(ValueError):parse(F,C,b"<!DOCTYPE informationTable>"+H)
    def test_contact(self):
        for v in ("","bad","a@example.com","x@y.com\nInjected"):
            with self.assertRaises(ValueError):validate_contact(v)
    def test_urls(self):
        self.assertTrue(urls(F)[1].endswith("/60471.xml"))
    def test_collect(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=Store(p/"main");s.init();q=p/"q";q.write_text(json.dumps({"mode":"configured_live","live_providers":{"sec13f":{"daily_units":8,"window":"UTC calendar day"}}}))
            a=Store(p/"archive");quota=QuotaManager(s,q);calls=[]
            def transport(u,contact):
                calls.append(u);return C if u.endswith("primary_doc.xml") else H
            kwargs=dict(transport=transport,clock=lambda:T,sleep=lambda n:None)
            self.assertEqual(collect(a,quota,F,"fixture@invalid.test",**kwargs)["rows"],1)
            self.assertEqual(collect(a,quota,F,"fixture@invalid.test",**kwargs)["status"],"already_captured")
            self.assertEqual(len(calls),2)
            with a.connect() as c:
                self.assertEqual(c.execute("SELECT count(*) FROM sec13f_documents").fetchone()[0],2)
