"""New controller tests only; all transport offline, isolated temporary state."""
import os,sys,time,tempfile,unittest,json,sqlite3
from pathlib import Path
from unittest.mock import patch
import tv_combined_canary_169 as c

LO=1798106400000
HI=LO+3600000
NOW=LO+1000
GOOD={"received":2,"acknowledged":2,"ack_shortfall":False,"storage_review":False}
def snapshot(t=NOW):
    return {"scope":"REMURA MAIN","utc_day":c.day(t),"captured_ms":t,
            "used":dict.fromkeys(c.LIMIT,100),"projected_remaining":dict.fromkeys(c.LIMIT,100),
            "d1_bytes":10000,"projected_d1_bytes":10000,"spool_bytes":5000,
            "projected_spool_bytes":5000,"database_count":7,"evidence":"synthetic fixture only"}
def config():
    return {"armed":True,"from_ms":LO,"until_ms":HI,"normal_session_evidence":"synthetic session only",
            "original_cost_evidence":"synthetic cost only"}
def write(p,x):
    p.write_text(json.dumps(x));p.chmod(0o600)
def resource(_):return 20*c.GIB,500*c.MIB,0
class Fake:
    def __init__(self):self.calls=[]
    def _request(self,route,body=None):
        self.calls.append(route)
        return {}
    def pull(self):return self._request("/pull")
    def ack(self):return self._request("/ack",{})
class Controller(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="sim-169-",dir=c.ROOT)
        self.root=Path(self.tmp.name)
        c.initialize(self.root,LO,HI)
        write(self.root/c.CFG,config())
        write(self.root/c.SNAP,snapshot())
    def tearDown(self): self.tmp.cleanup()
    def lane(self,n=NOW):return c.select(self.root,LO,HI,n)
    def counters(self):
        with sqlite3.connect(self.root/c.STATE) as db:
            return dict((x[0],x[1:]) for x in db.execute("SELECT lane,polls,acks,failures,next_ms FROM lanes"))
    def test_primary_healthy(self):self.assertEqual(c.primary_guard(GOOD,2),"eligible")
    def test_primary_missing_storage(self):self.assertEqual(c.primary_guard({},2),"primary_storage")
    def test_primary_partial_ack(self):self.assertEqual(c.primary_guard(dict(GOOD,acknowledged=1),2),"primary_ack")
    def test_primary_saturated(self):self.assertEqual(c.primary_guard(dict(GOOD,received=24,acknowledged=24),2),"primary_saturated")
    def test_primary_timeout_busy(self):
        self.assertEqual(c.primary_guard(GOOD,20),"elapsed_budget")
        self.assertEqual(c.primary_guard(dict(GOOD,state="lifecycle_busy"),0),"primary_state")
    def test_round_robin_and_slot(self):
        self.assertEqual(self.lane()[0],"original")
        self.assertEqual(self.lane(),(None,"slot_used"))
        self.assertEqual(self.lane(NOW+60000)[0],"delayed")
        self.assertEqual(self.lane(NOW+120000)[0],"original")
    def test_restart_no_reset(self):
        self.lane()
        with self.assertRaises(FileExistsError):c.initialize(self.root,LO,HI)
        self.assertEqual(self.lane(),(None,"slot_used"))
    def test_backward_time(self):
        self.lane(NOW+120000)
        self.assertEqual(self.lane(NOW),(None,"slot_used"))
    def test_scope_mismatch(self):
        with self.assertRaises(c.Stop):c.select(self.root,LO+1,HI,NOW)
    def test_attempt_before_network(self):
        lane=self.lane()[0]
        fake=Fake()
        def fail(*_):
            self.assertEqual(self.counters()[lane][0],1)
            raise OSError("network")
        fake._request=fail
        c.guard_transport(fake,self.root,lane,LO,HI,NOW//60000,lambda:NOW)
        with self.assertRaises(OSError):fake.pull()
        self.assertEqual(self.counters()[lane][0],1)
        with self.assertRaises(c.Stop):fake.pull()
    def test_ack_and_duplicate(self):
        lane=self.lane()[0]
        fake=c.guard_transport(Fake(),self.root,lane,LO,HI,NOW//60000,lambda:NOW)
        with self.assertRaises(c.Stop):fake.ack()
        fake.pull();fake.ack()
        self.assertEqual(self.counters()[lane][:2],(1,1))
        with self.assertRaises(c.Stop):fake.ack()
    def test_expired_no_attempt(self):
        lane=self.lane()[0]
        fake=c.guard_transport(Fake(),self.root,lane,LO,HI,NOW//60000,lambda:HI+c.GRACE)
        with self.assertRaises(c.Stop):fake.pull()
        self.assertEqual(self.counters()[lane][0],0)
    def test_poll_cap(self):
        with c.txn(self.root) as db:db.execute("UPDATE lanes SET polls=60")
        self.assertEqual(self.lane(),(None,"poll_budget"))
    def test_ack_cap(self):
        with c.txn(self.root) as db:db.execute("UPDATE lanes SET acks=40 WHERE lane='original'")
        self.assertEqual(self.lane()[0],"delayed")
    def test_lock(self):
        with c.lock(self.root):
            with self.assertRaises(BlockingIOError):
                with c.lock(self.root): pass
    def test_quota_projected(self):
        s=snapshot();s["projected_remaining"]["writes"]=79000
        with self.assertRaisesRegex(c.Stop,"quota_writes"):c.quota(s,NOW,*resource(None))
    def test_quota_snapshot_age_and_scope(self):
        s=snapshot();s["captured_ms"]=NOW-900001
        with self.assertRaises(c.Stop):c.quota(s,NOW,*resource(None))
        s=snapshot();s["scope"]="LAB"
        with self.assertRaises(c.Stop):c.quota(s,NOW,*resource(None))
    def test_quota_resources(self):
        for args in [(11*c.GIB,500*c.MIB,0),(20*c.GIB,299*c.MIB,0),(20*c.GIB,500*c.MIB,64*c.MIB)]:
            with self.assertRaises(c.Stop):c.quota(snapshot(),NOW,*args)
    def test_quota_storage(self):
        s=snapshot();s["spool_bytes"]=399999999
        with self.assertRaises(c.Stop):c.quota(s,NOW,*resource(None))
        s=snapshot();s["database_count"]=9
        with self.assertRaises(c.Stop):c.quota(s,NOW,*resource(None))
    def test_cross_utc_rejected(self):
        cfg=config()
        cfg["from_ms"]=int(__import__("datetime").datetime(2026,12,24,23,30,tzinfo=__import__("datetime").timezone.utc).timestamp()*1000)
        cfg["until_ms"]=cfg["from_ms"]+60000
        with self.assertRaises(c.Stop):c.window(cfg)
    def test_missing_evidence(self):
        cfg=config();cfg["original_cost_evidence"]="PENDING"
        with self.assertRaises(c.Stop):c.window(cfg)
    def test_file_permissions_and_duplicate(self):
        p=self.root/c.SNAP;p.chmod(0o644)
        with self.assertRaises(c.Stop):c.read_json(p)
        p.chmod(0o600);p.write_text('{"a":1,"a":2}')
        with self.assertRaises(c.Stop):c.read_json(p)
    def test_credential_separation(self):
        p=self.root/c.CREDENTIALS;write(p,{"original":"a"*64,"delayed":"b"*64})
        with self.assertRaises(c.Stop):c.credentials(self.root,"a"*64)
        self.assertEqual(len(c.credentials(self.root,"c"*64)),2)
    def test_hard_timeout(self):
        t=time.monotonic()
        result=c.bounded(lambda:time.sleep(3),0.15)
        self.assertEqual(result["state"],"deadline")
        self.assertLess(time.monotonic()-t,1.5)
    def test_kill_after_durable_reserve(self):
        lane=self.lane()[0]
        def killed():
            c.charge(self.root,lane,"pull",LO,HI,NOW//60000,NOW)
            os._exit(7)
        self.assertEqual(c.bounded(killed,1)["state"],"child_interrupted")
        self.assertEqual(self.counters()[lane][0],1)
        self.assertEqual(self.lane(),(None,"slot_used"))
    def test_partial_ack_backoff(self):
        def run(root,lane,lo,hi,slot,token):
            fake=c.guard_transport(Fake(),root,lane,lo,hi,slot,lambda:NOW)
            fake.pull();fake.ack()
            return {"received":1,"deleted":0,"ack_shortfall":True}
        r=c.work(self.root,"c"*64,now=lambda:NOW,resource_fn=resource,runner=run)
        self.assertTrue(r["ack_shortfall"])
        self.assertEqual(self.counters()["original"][:3],(1,1,1))
        self.assertEqual(self.lane(NOW+60000)[0],"delayed")
    def test_actual_unified_sim_empty(self):
        u=c.load_unified()
        def runner(root,lane,lo,hi,slot,token):
            a=u.UnifiedArchive(root/"sim-168-169.sqlite",u.C.SIM,lo,hi,clock=lambda:NOW)
            class F(Fake):
                def _request(self,route,body=None):
                    self.calls.append(route)
                    return {"mode":u.C.MODE if lane=="original" else u.MODE,"packets":[]}
            fake=c.guard_transport(F(),root,lane,lo,hi,slot,lambda:NOW)
            return (u.sync_original_once if lane=="original" else u.sync_delayed_once)(a,fake)
        r=c.work(self.root,"c"*64,now=lambda:NOW,resource_fn=resource,runner=runner)
        self.assertEqual((r["lane"],r["received"]),("original",0))
        self.assertEqual(self.counters()["original"][:3],(1,0,0))
        write(self.root/c.SNAP,snapshot(NOW+60000))
        # runner's simulated receipt clock remains in the valid common window.
        r=c.work(self.root,"c"*64,now=lambda:NOW+60000,resource_fn=resource,runner=runner)
        self.assertEqual((r["lane"],r["received"]),("delayed",0))
    def test_exact_live_class_guard_no_http(self):
        u=c.load_unified(); lane=self.lane()[0]
        t=u.C.CandidateTransport("a"*64)
        t._request=lambda route,body=None:{"mode":u.C.MODE,"packets":[]}
        self.assertIs(type(c.guard_transport(t,self.root,lane,LO,HI,NOW//60000,lambda:NOW)),u.C.CandidateTransport)
        self.assertEqual(t.pull()["packets"],[])
        self.assertEqual(self.counters()[lane][0],1)
    def test_dispatch_overlap_disabled_and_primary(self):
        from collectors import tv_rc34_canary_146 as old
        cfg=config()
        write(self.root/old.CONFIG,{"from_ms":LO,"until_ms":HI})
        with patch("collectors.tv_rc34_canary_151.run_if_due",return_value={"state":"legacy"}) as legacy:
            args=(self.root,GOOD,0,lambda:None)
            kw={"production_token":"c"*64,"root":self.root,"now":lambda:NOW,"clock":lambda:1}
            self.assertEqual(c.dispatch_after_primary(*args,**kw)["reason"],"legacy_window_overlap")
            self.assertEqual(c.dispatch_after_primary(self.root,dict(GOOD,received=24,acknowledged=24),0,lambda:None,**kw)["reason"],"primary_saturated")
            self.assertEqual(legacy.call_count,0)
            cfg["armed"]=False;write(self.root/c.CFG,cfg)
            self.assertEqual(c.dispatch_after_primary(*args,**kw)["state"],"legacy")
            self.assertEqual(legacy.call_count,1)
if __name__=="__main__":unittest.main(verbosity=2)
