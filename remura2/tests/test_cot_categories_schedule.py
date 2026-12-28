import json,tempfile,unittest
from datetime import datetime,timezone
from pathlib import Path
from urllib.error import HTTPError
from engine.storage import Store
from engine.quota import QuotaManager
from collectors import cot_categories as cat
from collectors.cot_categories_schedule import refresh
NOW='2026-12-28T16:00:00Z'
def row(d,code,date):
    groups=cat.GROUPS[d]
    r={f:'10' for fs in groups.values() for f in fs}
    oi=sum(20 if len(fs)==3 else 10 for fs in groups.values())
    return dict(r,report_date_as_yyyy_mm_dd=date+'T00:00:00.000',cftc_contract_market_code=code,market_and_exchange_names='TEST',open_interest_all=str(oi))
class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        p=Path(t.name);self.s=Store(p/'db');self.s.init()
        q=p/'quota.json';q.write_text(json.dumps({'mode':'configured_live','live_providers':{'cftc':{'daily_units':8,'window':'UTC calendar day'}}}));self.q=QuotaManager(self.s,q);self.calls=[]
        for d in cat.IDS:
            cat.persist(self.s,d,[row(d,k,'2026-12-14') for k in cat.SCOPE[d]],'2026-12-01','2026-12-18','2026-12-17T19:00:00Z','a'*64)
        for d in ('tff','disagg'):
            for k in cat.SCOPE[d]:
                self.s.observe('cftc',k,'cot_'+d,'2026-12-21T00:00:00Z','2026-12-23T21:00:00Z','2026-12-23T21:00:00Z',{},synthetic=False)
    def fetch(self,d,*a):
        self.calls.append(d)
        return [row(d,k,'2026-12-21') for k in cat.SCOPE[d]],'b'*64
    def runrefresh(self,f=None):return refresh(self.s,self.q,clock=lambda:NOW,transport=f or self.fetch)
    def test_success(self):
        r=self.runrefresh();self.assertEqual(r['status'],'ok');self.assertEqual(self.calls,list(cat.IDS))
        self.assertEqual(sum(v['inserted'] for v in r['results'].values()),28)
        with self.s.connect() as c:
            self.assertEqual(c.execute("SELECT used FROM budgets WHERE provider='cftc'").fetchone()[0],3)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM observations WHERE received_at LIKE '2026-12-28%' AND available_at=received_at").fetchone()[0],28)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM observations WHERE series IN ('cot_tff','cot_disagg')").fetchone()[0],14)
    def test_quota(self):
        self.q.reserve('cftc','other',6,now=NOW);self.assertEqual(self.runrefresh()['status'],'quota_hold');self.assertEqual(self.calls,[])
    def test_429(self):
        def fail(d,*a):self.calls.append(d);raise HTTPError('https://example.invalid',429,'limit',{},None)
        self.assertEqual(self.runrefresh(fail)['status'],'hold');self.assertEqual(self.calls,['tff'])
    def test_missing(self):
        def partial(d,*a):self.calls.append(d);return [row(d,cat.SCOPE[d][0],'2026-12-21')],'b'*64
        r=self.runrefresh(partial);self.assertEqual(r['results']['tff']['status'],'freshness_hold');self.assertEqual(self.calls,['tff'])
    def test_gap(self):
        with self.s.connect() as c:c.execute("DELETE FROM observations WHERE series='cot_categories_tff_v1'")
        self.assertEqual(self.runrefresh()['status'],'gap_hold');self.assertEqual(self.calls,[])
    def test_duplicate(self):
        self.assertEqual(self.runrefresh()['status'],'ok');self.calls=[];self.assertEqual(self.runrefresh()['status'],'hold');self.assertEqual(self.calls,[])
if __name__=='__main__':unittest.main()
