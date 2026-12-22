"""Offline synthetic tests, no network/production. R2-NEW.151."""
import json, os, sys, tempfile, time, unittest, sqlite3
from pathlib import Path
from unittest.mock import patch
ROOT=Path("/srv/remura2")
STAGE=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT/"tests"),str(ROOT/"stage-r2-new-146")]
import collectors
collectors.__path__=[str(STAGE/"collectors"),*collectors.__path__]
from collectors import tv_rc34_canary_151 as new
from collectors import tv_rc34_canary_146 as old
from test_canary_146 import candidate
from test_tradingview_science_v3 import T
from test_tradingview_science_v3_production_pull import packet, Transport

LO=T-T%300000; HI=LO+3600000
def primary(n=0):
    return {"received":n,"acknowledged":n,"ack_shortfall":False}

class Test(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        p=self.root/old.CONFIG
        p.write_text(json.dumps({"from_ms":LO,"until_ms":HI}))
        os.chmod(p,0o600)
        # Test-only DB: floor overridden for fixture; no real collector file touched.
        self.arc=old.CanaryArchive(self.root/old.NAME,floor=0)
    def test_admission_any_minute(self):
        for minute in range(5):
            self.assertEqual(new.admission(LO+minute*60000,1,primary(),LO,HI),"eligible")
        self.assertFalse(old.due(LO+120000,1,primary(),LO,HI))
    def test_full_and_ack_and_state(self):
        for r,reason in [(primary(24),"primary_saturated"),
                         ({**primary(8),"acknowledged":7},"primary_ack"),
                         ({**primary(),"ack_shortfall":True},"primary_ack"),
                         ({**primary(),"state":"lifecycle_busy"},"primary_state"),
                         ({},"primary_unknown"),
                         ({**primary(),"received":True},"primary_unknown")]:
            self.assertEqual(new.admission(LO,1,r,LO,HI),reason)
    def test_time_and_window(self):
        for e in (-1,20,21,float("nan"),float("inf")):
            self.assertEqual(new.admission(LO,e,primary(),LO,HI),"elapsed_budget")
        for t in (LO-1,HI+3600000):
            self.assertEqual(new.admission(t,1,primary(),LO,HI),"outside_window")
        self.assertEqual(new.admission(HI+3599999,1,primary(),LO,HI),"eligible")
    def test_burst_model(self):
        queue=drain=0; old_queue=0; maxq=0; calls=0
        for minute in range(120):
            now=LO+minute*60000
            if minute<60 and minute%5==0:queue+=1;old_queue+=1
            r=primary(24 if minute%5 in (0,1) else 0)
            if old.due(now,1,r,LO,HI):old_queue-=min(4,old_queue)
            if new.admission(now,1,r,LO,HI)=="eligible":
                calls+=1; n=min(4,queue);drain+=n;queue-=n
            maxq=max(maxq,queue)
        self.assertEqual((queue,drain,old_queue,maxq,calls),(0,12,12,1,72))
    def test_continuous_saturation_never_preempts(self):
        for minute in range(120):
            self.assertEqual(new.admission(LO+minute*60000,1,primary(24),LO,HI),"primary_saturated")
    def test_disabled_no_transport(self):
        (self.root/old.CONFIG).unlink()
        def bad():raise AssertionError("transport called")
        self.assertEqual(new.run_if_due(self.root,primary(),0,bad),{"state":"disabled"})
    def test_expired_and_saturated_no_transport(self):
        def bad():raise AssertionError("transport called")
        for t,r in [(HI+3600000,primary()),(LO,primary(24))]:
            self.assertEqual(new.run_if_due(self.root,r,0,bad,now=lambda:t/1000,clock=lambda:1)["state"],"not_due")
    def test_commit_then_ack_and_duplicate(self):
        p=packet(candidate());arc=self.arc
        class Check(Transport):
            def ack(self,digests):
                # Query independent sqlite connection, not uncommitted transaction.
                with sqlite3.connect(arc.path) as con:
                    assert [x[0] for x in con.execute("select sha256 from packets")]==digests
                return super().ack(digests)
        # Directly use real archive class/floor; actual run_if_due creates it itself.
        r=primary()
        result=new.run_if_due(self.root,r,0,lambda:Check([p],mode=old.MODE),now=lambda:(LO+120000)/1000,clock=lambda:1)
        self.assertEqual((result["received"],result["acknowledged"],result["results"]),(1,1,["archived"]))
        result=new.run_if_due(self.root,r,0,lambda:Check([p],mode=old.MODE),now=lambda:(LO+180000)/1000,clock=lambda:1)
        self.assertEqual(result["results"],["duplicate"])
        self.assertEqual(r,primary())
    def test_lost_ack_retains_raw(self):
        p=packet(candidate())
        out=new.run_if_due(self.root,primary(),0,lambda:Transport([p],mode=old.MODE,failure=True),now=lambda:(LO+120000)/1000,clock=lambda:1)
        self.assertTrue(out["state"].startswith("ERROR:"))
        out=new.run_if_due(self.root,primary(),0,lambda:Transport([p],mode=old.MODE),now=lambda:(LO+180000)/1000,clock=lambda:1)
        self.assertEqual(out["results"],["duplicate"])
    def test_bad_packet_no_ack(self):
        p=packet(candidate());p["sha"]="0"*64; tx=Transport([p],mode=old.MODE)
        out=new.run_if_due(self.root,primary(),0,lambda:tx,now=lambda:(LO+120000)/1000,clock=lambda:1)
        self.assertTrue(out["state"].startswith("ERROR:"))
        self.assertFalse(tx.acks)
        with sqlite3.connect(self.arc.path) as con:self.assertEqual(con.execute("select count(*) from packets").fetchone()[0],0)
if __name__=="__main__":unittest.main()
