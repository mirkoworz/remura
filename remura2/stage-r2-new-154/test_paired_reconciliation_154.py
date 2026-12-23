"""R2-NEW.154 tests: synthetic isolated fixtures only; no production writes."""
import csv, hashlib, json, sqlite3, tempfile, unittest, zlib
from datetime import datetime, timezone
from pathlib import Path
from paired_reconciliation_154 import analyze

START=1798004400000
END=START+300000
AVAILABLE=END+100000
def fixture():
    m1=[[START+i*60000,START+(i+1)*60000,100,101,99,100,10] for i in range(5)]
    old=[r[:] for r in m1];old[-1][-1]=3
    x={'schema':'remura.qa.m1.reconcile.v1','symbol':'FX:EURUSD','session':'regular','bar_open_ms':START,'bar_close_ms':END,
       'observed_ms':END+61000,'capture_close_ms':END+60000,'mintick':0.01,'contiguous':True,'m5':[100,101,99,100,50],'m1':m1}
    z={'snapshot':{'confirmed':True,'realtime':True,'version':'1.0.0-rc3.3','timeframe':'5','bar_open_ms':START,'bar_close_ms':END,'sent_clock_ms':END+1000,
                   'ohlc':{'open':100,'high':101,'low':99,'close':100}},
       'chart':{'ticker_standard':'FX:EURUSD','mintick':0.01,'volume':50},'clock':{'chart_session':'regular'},'m1':{'rows':old}}
    return x,z

class PairTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.csv=self.root/'test.csv'; self.db=self.root/'fixture.sqlite'
        self.x,self.z=fixture()
    def logs(self,*xs):
        with self.csv.open('w',newline='',encoding='utf-8') as f:
            w=csv.writer(f);w.writerow(['Data','Messaggio'])
            for x in xs:
                w.writerow([datetime.fromtimestamp(x['observed_ms']/1000,timezone.utc).isoformat(),json.dumps(x)])
    def original(self,*,conflict=0,bad_sha=False,omit=False,close=END):
        raw=json.dumps(self.z).encode(); digest=hashlib.sha256(raw).hexdigest()
        with sqlite3.connect(self.db) as c:
            c.execute('CREATE TABLE packets(sha256 TEXT, close_ms INTEGER,received_us INTEGER,identity_conflict INTEGER,compressed BLOB,symbol TEXT)')
            if not omit:c.execute('INSERT INTO packets VALUES (?,?,?,?,?,?)',('0'*64 if bad_sha else digest,close,(END+2000)*1000,conflict,zlib.compress(raw),'FX:EURUSD'))
    def check(self):return analyze(self.csv,self.db,AVAILABLE)
    def test_corrected_volume_and_duplicate(self):
        self.logs(self.x,{**self.x,'observed_ms':self.x['observed_ms']+1});self.original()
        out=self.check();s=out['summary']
        self.assertEqual((s['unique_m5'],s['identical_market_duplicate_rows'],s['original_bad_later_good'],s['m1_changed_bars']),(1,1,1,1))
        self.assertEqual(out['pairs'][0]['available_to_remura_ms'],AVAILABLE)
        self.assertFalse(out['provider_refetch_certified'])
    def test_conflicting_duplicates(self):
        self.logs(self.x,{**self.x,'m5':[100,101,99,100,51]});self.original()
        with self.assertRaisesRegex(ValueError,'conflicting log duplicates'):self.check()
    def test_missing_original(self):
        self.logs(self.x);self.original(omit=True)
        with self.assertRaisesRegex(ValueError,'coverage'):self.check()
    def test_original_sha(self):
        self.logs(self.x);self.original(bad_sha=True)
        with self.assertRaisesRegex(ValueError,'original SHA'):self.check()
    def test_original_identity_conflict(self):
        self.logs(self.x);self.original(conflict=1)
        with self.assertRaisesRegex(ValueError,'conflict'):self.check()
    def test_capture_time(self):
        self.logs({**self.x,'capture_close_ms':END+1000});self.original()
        with self.assertRaisesRegex(ValueError,'log time'):self.check()
    def test_missing_observation(self):
        self.logs(self.x,{**self.x,'bar_close_ms':END+600000,'bar_open_ms':START+600000,'capture_close_ms':END+660000,'observed_ms':END+661000});self.original()
        with self.assertRaisesRegex(ValueError,'missing M5 observations'):self.check()
    def test_observation_later_than_ingestion(self):
        self.logs(self.x);self.original()
        with self.assertRaisesRegex(ValueError,'clock'):analyze(self.csv,self.db,END+60000)
    def test_sent_after_observation(self):
        self.logs(self.x);self.z['snapshot']['sent_clock_ms']=END+70000;self.original()
        with self.assertRaisesRegex(ValueError,'observation order'):self.check()

if __name__=='__main__':unittest.main(verbosity=2)
