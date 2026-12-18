import json,tempfile,unittest
from pathlib import Path
from collectors.sec13f import SCHEMA as HOLDINGS
from collectors.sec13f_discovery import store_capture
from collectors.sec13f_resolver import resolve,index_url,queue,process
from engine.storage import Store
from engine.quota import QuotaManager
from test_sec13f import C,H,F,T
ROW=(F[0],F[1],"13F-HR",F[2],F[3],"xslForm13F_X02/primary_doc.xml")
def index(row=ROW,name="60471.xml"):
    parent=index_url(row).rsplit("/",1)[0].replace("https://www.sec.gov","")
    return ('<table><tr><td>1</td><td>cover</td><td><a href="'+parent+'/xslForm13F_X02/primary_doc.xml">primary_doc.xml</a></td><td>'+row[2]+'</td><td>123</td></tr><tr><td>2</td><td>holdings</td><td><a href="'+parent+'/'+name+'">'+name+'</a></td><td>INFORMATION TABLE</td><td>456</td></tr></table>').encode()
class Resolver(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        p=Path(self.t.name);self.a=Store(p/"holdings");self.a.init()
        with self.a.connect() as c:c.executescript(HOLDINGS)
        self.s=Store(p/"state");m=Store(p/"main");m.init();q=p/"q";q.write_text(json.dumps({"live_providers":{"sec13f":{"daily_units":8,"window":"UTC calendar day"}},"mode":"configured_live"}));self.q=QuotaManager(m,q);self.d=Store(p/"discovery")
    def test_resolve(self):
        self.assertEqual(resolve(ROW,index()),"60471.xml")
    def test_wrong_host(self):
        with self.assertRaises(ValueError):resolve(ROW,index().replace(b'href="/Archives',b'href="https://bad.example/Archives'))
    def test_ambiguous(self):
        r=index().replace(b'</table>',b'<tr><td>3</td><td>x</td><td><a href="other.xml">x</a></td><td>INFORMATION TABLE</td></tr></table>')
        with self.assertRaises(ValueError):resolve(ROW,r)
    def test_notice(self):
        with self.assertRaises(ValueError):index_url((ROW[0],ROW[1],"13F-NT",*ROW[3:]))
    def test_queue(self):
        data={"cik":int(ROW[0]),"filings":{"recent":{"accessionNumber":[ROW[1]],"form":[ROW[2]],"reportDate":[ROW[3]],"filingDate":[ROW[4]],"primaryDocument":[ROW[5]]}}}
        store_capture(self.d,ROW[0],json.dumps(data).encode(),T)
        self.assertEqual(queue(self.d.path,self.a.path,T),([ROW],0))
    def test_live_shape(self):
        calls=[]
        def ix(*a):calls.append("index");return index()
        def doc(u,*a):calls.append(u);return C if u.endswith("primary_doc.xml") else H
        args=(self.a,self.s,self.q,ROW,"fixture@invalid.test")
        kw=dict(get_index=ix,get_doc=doc,clock=lambda:T,sleep=lambda n:None)
        self.assertEqual(process(*args,**kw)["status"],"ok")
        self.assertEqual(process(*args,**kw)["status"],"already_captured")
        self.assertEqual(len(calls),3)
    def test_quota(self):
        self.q.reserve("sec13f","prior",units=6,now=T)
        self.assertEqual(process(self.a,self.s,self.q,ROW,"fixture@invalid.test",get_index=lambda *a:self.fail("network"),clock=lambda:T)["status"],"quota_deferred")
    def test_form(self):
        r=process(self.a,self.s,self.q,ROW,"fixture@invalid.test",get_index=lambda *a:index(),get_doc=lambda *a:C.replace(b"13F-HR",b"13F-HR/A"),clock=lambda:T,sleep=lambda n:None)
        self.assertEqual(r["status"],"error")
        self.assertEqual(process(self.a,self.s,self.q,ROW,"fixture@invalid.test",clock=lambda:T)["status"],"already_attempted")
    def test_amendment(self):
        row=(ROW[0],ROW[1],"13F-HR/A",*ROW[3:])
        c=C.replace(b"13F-HR",b"13F-HR/A").replace(b"</coverPage>",b"<isAmendment>true</isAmendment><amendmentNo>1</amendmentNo><amendmentInfo><amendmentType>RESTATEMENT</amendmentType></amendmentInfo></coverPage>")
        r=process(self.a,self.s,self.q,row,"fixture@invalid.test",get_index=lambda *a:index(row),get_doc=lambda u,*a:c if u.endswith("primary_doc.xml") else H,clock=lambda:T,sleep=lambda n:None)
        self.assertEqual(r["status"],"ok")
        with self.a.connect() as db:self.assertEqual(db.execute("SELECT form,amendment_type,amendment_no FROM sec13f_filings").fetchone(),("13F-HR/A","RESTATEMENT","1"))
    def test_cached_index(self):
        args=(self.a,self.s,self.q,ROW,"fixture@invalid.test")
        first=process(*args,get_index=lambda *a:index(),get_doc=lambda *a:b"bad XML",clock=lambda:T,sleep=lambda n:None)
        self.assertEqual(first["status"],"error")
        next_day="2026-12-19T07:40:00Z"
        r=process(*args,get_index=lambda *a:self.fail("index already cached"),get_doc=lambda u,*a:C if u.endswith("primary_doc.xml") else H,clock=lambda:next_day,sleep=lambda n:None)
        self.assertEqual(r["status"],"ok")
        with self.q.store.connect() as db:self.assertEqual(db.execute("SELECT used FROM budgets WHERE day=?",("2026-12-19",)).fetchone()[0],2)
    def test_wrong_directory(self):
        with self.assertRaises(ValueError):resolve(ROW,index().replace(b"000119312526463399/",b"000119312526463398/"))
