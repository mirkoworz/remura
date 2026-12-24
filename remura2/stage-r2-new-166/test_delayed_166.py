import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import delayed_166 as D
C=D.C
LO=1798020000000
# Explicitly synthetic M5-aligned epoch.
LO-=LO%300000
HI=LO+3600000
def payload(lane="154B",e=LO,delta=65000,volume=1):
    b=e-300000
    rows=[[b+i*60000,b+(i+1)*60000,20,20,20,20,volume] for i in range(5)]
    x={"schema":"remura.qa.m5shift.reconcile.v1" if lane=="154B" else "remura.qa.m1.reconcile.v1",
       "symbol":"OANDA:XAGUSD","session":"regular","bar_open_ms":b,"bar_close_ms":e,
       "observed_ms":e+delta,"mintick":0.00001,"contiguous":True,"m1":rows}
    x["m5_previous_chart" if lane=="154B" else "m5"]=[20,20,20,20,volume*5]
    x["first_next_m1_ms" if lane=="154B" else "capture_close_ms"]=e if lane=="154B" else e+60000
    return json.dumps(x,separators=(",",":")).encode()
def counts(a):
    with a.read() as c:return tuple(c.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in ("raw_records","available"))
def read_raw(a):
    with a.read() as c:return c.execute("SELECT sha,source_ms,edge_ms,durable_ms FROM raw_records JOIN available USING(sha)").fetchall()

class Clock:
    def __init__(self,value):self.value=value;self.n=0;self.fail_at=None
    def __call__(self):
        self.n+=1
        if self.n==self.fail_at:raise OSError("simulated crash")
        return self.value

class TestDelayed(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=D.STAGE_ROOT)
        self.p=Path(self.tmp.name)/"sim-166-test.sqlite"
        self.clock=Clock(LO+200000)
    def tearDown(self):self.tmp.cleanup()
    def archive(self,lo=LO,hi=HI):
        return D.DelayedArchive(self.p,lo,hi,clock=self.clock)
    def queue(self):
        return D.MemoryEdge(LO,HI)
    def test_exact_three_clocks(self):
        a=self.archive();q=self.queue();raw=payload();q.receive(raw,"154B",LO+70000)
        r=D.sync_delayed_once(a,q)
        h=C.wire_sha(raw)
        self.assertEqual((r["received"],r["deleted"],a.restore(h)),(1,1,raw))
        self.assertEqual(read_raw(a),[(h,LO+65000,LO+70000,LO+200000)])
        self.assertEqual(a.temporal(LO,LO+199999)["sources"]["154B"],[])
        self.assertTrue(a.temporal(LO,LO+200000)["edge_receipts_simulated"])
    def test_duplicate_and_replay(self):
        a=self.archive();q=self.queue();raw=payload()
        self.assertEqual(q.receive(raw,"154B",LO+70000),"queued")
        self.assertEqual(q.receive(raw,"154B",LO+71000),"duplicate")
        D.sync_delayed_once(a,q);old=read_raw(a)
        q.receive(raw,"154B",LO+72000);self.clock.value+=1000
        self.assertEqual(list(D.sync_delayed_once(a,q)["results"].values()),["duplicate"])
        self.assertEqual(read_raw(a),old)
    def test_invalid_lane_clock_and_scope(self):
        q=self.queue()
        for raw,lane,t in [(payload(),"152",LO+70000),(payload(),"154B",LO+64000),
          (payload(),"154B",LO+185001),(payload(e=HI),"154B",HI+70000),
          (payload(delta=59000),"154B",LO+70000),(b" "*4097,"154B",LO+70000),
          (payload().replace(b'OANDA:XAGUSD',b'OANDA:XAUUSD'),"154B",LO+70000),
          (payload().replace(b'"contiguous":true',b'"contiguous":false'),"154B",LO+70000)]:
            with self.assertRaises((ValueError,TypeError)):q.receive(raw,lane,t)
        self.assertEqual(len(q.pending),0)
    def test_empty(self):
        a=self.archive();q=self.queue();self.assertEqual(D.sync_delayed_once(a,q)["received"],0);self.assertEqual(q.acks,0)
    def test_corrupt_batch_atomic(self):
        a=self.archive();q=self.queue()
        q.receive(payload(),"154B",LO+70000);q.receive(payload("152"),"152",LO+70000)
        p=q.pull();p["packets"][1]["sha"]="0"*64
        with patch.object(q,"pull",return_value=p):
            with self.assertRaises(ValueError):D.sync_delayed_once(a,q)
        self.assertEqual((counts(a),q.acks,len(q.pending)),((0,0),0,2))
    def test_future_receipt(self):
        a=self.archive();q=self.queue();q.receive(payload(delta=160000),"154B",LO+220000)
        with self.assertRaises(ValueError):D.sync_delayed_once(a,q)
        self.assertEqual(counts(a),(0,0))
    def test_bounded_queue(self):
        q=self.queue()
        for i in range(D.PACKET_LIMIT):q.receive(payload(delta=65000+i),"154B",LO+70000)
        with self.assertRaises(ValueError):q.receive(payload(delta=66000),"154B",LO+70000)
        self.assertEqual(len(q.pending),D.PACKET_LIMIT)
    def test_crash_before_availability(self):
        a=self.archive();q=self.queue();q.receive(payload(),"154B",LO+70000);self.clock.fail_at=3
        with self.assertRaises(OSError):D.sync_delayed_once(a,q)
        self.assertEqual((counts(a),q.acks),((1,0),0))
        self.clock.value+=1000
        D.sync_delayed_once(a,q)
        self.assertEqual((counts(a),q.acks),((1,1),1))
        self.assertEqual(read_raw(a)[0][-1],self.clock.value)
    def test_lost_ack(self):
        a=self.archive();q=self.queue();q.receive(payload(),"154B",LO+70000)
        with patch.object(q,"ack",side_effect=ConnectionError("simulated")):
            with self.assertRaises(ConnectionError):D.sync_delayed_once(a,q)
        old=read_raw(a);self.clock.value+=1000
        self.assertEqual(D.sync_delayed_once(a,q)["deleted"],1)
        self.assertEqual(read_raw(a),old)
    def test_grace(self):
        a=self.archive();q=self.queue();q.receive(payload(),"154B",LO+70000)
        self.clock.value=HI+C.GRACE
        with self.assertRaises(ValueError):D.sync_delayed_once(a,q)
        self.assertEqual((counts(a),q.acks),((0,0),0))
    def test_namespace_and_qa_separation(self):
        with self.assertRaises(ValueError):D.DelayedArchive(C.PRIVATE/"sim-166-invalid.sqlite",LO,HI)
        a=self.archive()
        with self.assertRaises(ValueError):a.append_qa(payload())
        self.assertEqual(counts(a),(0,0))
    def test_native_integration_conflict_and_asof(self):
        # One known discordant native bar exercises the new delayed edge path,
        # not a repeat of the .164 QA replay. All receipt clocks are synthetic.
        root=C.ROOT/"private/tv-qa-163"
        def msgs(name):
            with (root/name).open(encoding="utf-8-sig",newline="") as f:
                return [r["Messaggio"] for r in csv.DictReader(f)]
        late={lane:{} for lane in D.LANES}
        for lane,name in (("154B","QA154B-XAG-M5.csv"),("152","QA152-XAG-M1.csv")):
            for m in msgs(name):
                raw=m.encode();late[lane][C.late(raw).close]=raw
        candidates=[]
        for m in msgs("RC35-XAG-M5.csv"):
            if not m.startswith("R160|WIRE|"):continue
            raw=m.split("|",2)[2].encode();x=C.parse_decimal(raw);e=x["snapshot"]["bar_close_ms"]
            if e in late["154B"] and e in late["152"] and x["delta_qa"]["m1_m5_volume_match"] is False:
                candidates.append((e,raw))
        self.assertTrue(candidates);e,raw=candidates[0]
        self.clock.value=e+30000;lo=e;hi=e+3600000
        a=self.archive(lo,hi);q=D.MemoryEdge(lo,hi)
        a.seed_original(raw,e+10000)
        self.assertEqual(a.temporal(e,self.clock.value)["state"],"PENDING_OR_MISSING_LATE")
        self.clock.value=e+300000
        for lane in D.LANES:
            r=late[lane][e];q.receive(r,lane,C.late(r).source_ms+1000)
        self.assertEqual(D.sync_delayed_once(a,q)["deleted"],2)
        out=a.temporal(e,self.clock.value)
        self.assertEqual(out["state"],"RECONCILED_OHLCV")
        self.assertFalse(out["science_promoted"]);self.assertFalse(out["provider_refetch_certified"])
        self.assertEqual(a.temporal(e,e+299999)["state"],"PENDING_OR_MISSING_LATE")
        for lane,r in [(k,late[k][e]) for k in D.LANES]:self.assertEqual(a.restore(C.wire_sha(r)),r)
        # Different valid payload, same event/lane retained as conflict.
        r=late["154B"][e];x=json.loads(r);x["m1"][-1][-1]+=1
        conflict=json.dumps(x,separators=(",",":")).encode()
        q.receive(conflict,"154B",C.late(conflict).source_ms+2000)
        self.clock.value+=1000;D.sync_delayed_once(a,q)
        self.assertEqual(a.temporal(e,self.clock.value)["state"],"LATE_CONFLICT")
        self.assertEqual(a.temporal(e,e+300000)["state"],"RECONCILED_OHLCV")
        print("NATIVE_SIM",e,out["state"],out["volume_difference"],"conflict_retained",counts(a))
    def test_boundary_exact_only(self):
        ev=D.BoundaryEvidence(clock=lambda:LO+10**8)
        self.assertEqual(len(ev.gaps),10)
        for (symbol,close),next_open in ev.gaps.items():
            state="PENDING_OR_MISSING_LATE";now=ev.available_ms
            self.assertEqual(ev.classify(symbol,close,now-1,state)["classification"],"NO_BOUNDARY_EVIDENCE_AS_OF")
            res=ev.classify(symbol,close,now,state)
            self.assertEqual(res["classification"],"OBSERVED_SESSION_BOUNDARY_RESEARCH_ONLY")
            self.assertEqual(res["next_open_ms"],next_open);self.assertFalse(res["science_promoted"])
            self.assertEqual(ev.classify(symbol,close+300000,now,state)["classification"],"NO_BOUNDARY_EVIDENCE_AS_OF")
            self.assertEqual(ev.classify(symbol,close,now,"LATE_CONFLICT")["classification"],"NOT_A_MISSING_LATE_CASE")

if __name__=="__main__":unittest.main(verbosity=2)
