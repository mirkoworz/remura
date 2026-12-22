"""Synthetic only; exact RC3.4 isolated route and unchanged RC3.3 behavior."""
import sys, tempfile, unittest, sqlite3, os, copy, json
from pathlib import Path
from contextlib import closing
ROOT=Path("/srv/remura2")
STAGE=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT/"tests")]
import collectors
collectors.__path__=[str(STAGE/"collectors"),*collectors.__path__]
from collectors import tv_rc34_canary_146 as c
from collectors import tradingview_science_v3_production_pull as b
from collectors import tradingview_science_v3 as legacy
from test_tradingview_science_v3 import fixture,raw,T
from test_tradingview_science_v3_production_pull import packet,Transport
def candidate(symbol=c.SYMBOL):
    x=fixture(symbol,"cfd");s=x["snapshot"];s["version"]=c.RELEASE;s["event_id"]=s["event_id"].rsplit("|",1)[0]+"|"+c.RELEASE
    x["configuration"]["indicator_version"]=c.RELEASE;x["cvd"]["model"]="D08_SEGMENT_MULTIMARKET_RC3.4"
    return x
class Test(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.a=c.CanaryArchive(self.root/c.NAME,floor=0)
    def rows(self,a=None):
        with closing((a or self.a).connect()) as db:return db.execute("SELECT sha256,compressed,raw_bytes,identity_conflict FROM packets").fetchall()
    def test_isolation_same_timestamp(self):
        prod=legacy.Archive(self.root/"prod.sqlite",synthetic=False,floor=0)
        p=packet(fixture(c.SYMBOL,"cfd"));q=packet(candidate())
        self.assertEqual(b.sync_once(prod,Transport([p],mode="PRODUCTION_INTERCLASS"))["acknowledged"],1)
        self.assertEqual(c.sync_once(self.a,Transport([q],mode=c.MODE))["acknowledged"],1)
        self.assertEqual([x[0] for x in self.rows(prod)],[p["sha"]]);self.assertEqual([x[0] for x in self.rows()],[q["sha"]])
        self.assertNotEqual(p["sha"],q["sha"])
        for arc,pk in ((prod,p),(self.a,q)):
            sha,z,n,conflict=self.rows(arc)[0];self.assertEqual(legacy.restore(z,n,sha),pk["body"].encode());self.assertEqual(conflict,0)
    def test_prod_rejects_rc34(self):
        p=legacy.Archive(self.root/"prod.sqlite",synthetic=False,floor=0)
        t=Transport([packet(candidate())],mode="PRODUCTION_INTERCLASS")
        with self.assertRaises((ValueError,legacy.Reject)):b.sync_once(p,t)
        self.assertFalse(t.acks);self.assertEqual(self.rows(p),[])
    def test_narrow_canary(self):
        for x in (fixture(c.SYMBOL,"cfd"),candidate("OANDA:XAUUSD"),candidate("FX:EURUSD")):
            t=Transport([packet(x)],mode=c.MODE)
            with self.assertRaises((ValueError,c.v.Reject)):c.sync_once(self.a,t)
            self.assertFalse(t.acks)
        self.assertEqual(self.rows(),[])
    def test_bad_cross_fields(self):
        for section,key,value in [("snapshot","profile","profile-2"),("cvd","model","D08_SEGMENT_MULTIMARKET_RC3.3"),("clock","chart_session","extended"),("configuration","indicator_version","1.0.0-rc3.3"),("chart","instrument_type","stock")]:
            x=candidate();x[section][key]=value;t=Transport([packet(x)],mode=c.MODE)
            with self.assertRaises((ValueError,c.v.Reject)):c.sync_once(self.a,t)
            self.assertFalse(t.acks)
    def test_production_transport_routes(self):
        p=b.ProductionTransport("a"*64);q=b.ProductionTransport("a"*64,canary=True)
        self.assertEqual(p.routes,("/v3/production/pull","/v3/production/ack"));self.assertEqual(p.timeout,10)
        self.assertEqual(q.routes,("/v3/canary/xag/pull","/v3/canary/xag/ack"));self.assertEqual(q.timeout,4)
        with self.assertRaises(ValueError):p.request(q.routes[0])
        with self.assertRaises(ValueError):q.request(p.routes[0])
    def test_ack_loss_then_replay(self):
        p=packet(candidate());t=Transport([p],mode=c.MODE,failure=True)
        with self.assertRaises(OSError):c.sync_once(self.a,t)
        self.assertEqual(len(self.rows()),1)
        self.assertEqual(c.sync_once(self.a,Transport([p],mode=c.MODE))["results"],["duplicate"])
        self.assertEqual(len(self.rows()),1)
    def test_commit_then_ack(self):
        p=packet(candidate());outer=self
        class Check(Transport):
            def ack(self,digests):
                outer.assertEqual([x[0] for x in outer.rows()],digests)
                return super().ack(digests)
        self.assertEqual(c.sync_once(self.a,Check([p],mode=c.MODE))["acknowledged"],1)
    def test_bad_packet_no_ack(self):
        x=packet(candidate());x["sha"]="0"*64;t=Transport([x],mode=c.MODE)
        with self.assertRaises(ValueError):c.sync_once(self.a,t)
        self.assertFalse(t.acks);self.assertFalse(self.rows())
    def test_failure_does_not_alter_primary(self):
        r={"received":9,"ack_shortfall":False};before=dict(r)
        self.assertEqual(c.run_if_due(self.root,r,0,lambda:None),{"state":"disabled"})
        self.assertEqual(r,before)
        (self.root/c.CONFIG).write_text("{}")
        os.chmod(self.root/c.CONFIG,0o600)
        self.assertTrue(c.run_if_due(self.root,r,0,lambda:None)["state"].startswith("ERROR:"))
        self.assertEqual(r,before)
    def test_poll_budget(self):
        lo=T-T%300000;now=lo+60000;hi=lo+3600000
        r={"received":8,"ack_shortfall":False}
        self.assertTrue(c.due(now,0,r,lo,hi))
        for t,e,q in [(now,15,r),(now+60000,0,r),(now,0,{"received":24,"ack_shortfall":False}),(now,0,{"received":1,"ack_shortfall":True}),(now+7200000,0,r)]:
            self.assertFalse(c.due(t,e,q,lo,hi))
    def test_diagnostic(self):
        s=candidate()["snapshot"];x={"schema":c.v.ERROR,"reason":"CORE_SIZE_LIMIT","symbol":c.SYMBOL,"event_id":s["event_id"],"bar_close_ms":s["bar_close_ms"]}
        self.assertEqual(c.sync_once(self.a,Transport([packet(x)],mode=c.MODE))["acknowledged"],1)
    def test_wrong_archive_or_mode(self):
        with self.assertRaises(ValueError):c.CanaryArchive(self.root/"prod.sqlite",floor=0)
        with self.assertRaises(ValueError):c.sync_once(self.a,Transport([packet(candidate())],mode="PRODUCTION_INTERCLASS"))
    def test_read_window(self):
        p=self.root/c.CONFIG;p.write_text(json.dumps({"from_ms":T,"until_ms":T+3600000}));os.chmod(p,0o600)
        self.assertEqual(c.read_window(p),(T,T+3600000))
        p.write_text(json.dumps({"from_ms":T,"until_ms":T+5400001}))
        with self.assertRaises(ValueError):c.read_window(p)
if __name__=="__main__":unittest.main()
