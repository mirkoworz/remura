"""Oracle integration with exact Node/SQLite pull fixture, simulated receipt clocks.
No real HTTP, no production DB, no official D1 billing claim.
"""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from email.message import Message

import unified_consumer_168 as U
C=U.C
FIXTURE=json.loads(Path(sys.argv.pop(1)).read_text())
LO,HI=FIXTURE["lo"],FIXTURE["hi"]
E=LO
assert FIXTURE["simulated"] is True
LATE=FIXTURE["batch"]["packets"]
OBS_END=max(p["received_ms"] for p in LATE)+10000
assert [p["sha"] for p in LATE]==FIXTURE["expected"]
def original():
    p=C.ROOT/"private/tv-qa-163/RC35-XAG-M5.csv"
    with p.open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            m=r["Messaggio"]
            if m.startswith("R160|WIRE|"):
                raw=m.split("|",2)[2].encode()
                if C.parse_decimal(raw)["snapshot"]["bar_close_ms"]==E:
                    v=C.verify(raw,C.wire_sha(raw))
                    return {"body":raw.decode(),"sha":v.raw_sha,"row_sha":v.row_sha,
                            "raw_bytes":len(raw),"received_ms":E+10000}
    raise AssertionError("native original missing")
P=original()
class Clock:
    def __init__(self,value):self.value=value;self.n=0;self.fail_at=None
    def __call__(self):
        self.n+=1
        if self.n==self.fail_at:raise OSError("simulated post-raw crash")
        return self.value
def counts(a):
    with a.read() as c:return tuple(c.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in ("raw_records","available"))
def receipt(a,sha):
    with a.read() as c:
        return c.execute("SELECT kind,source_ms,edge_ms,durable_ms FROM raw_records JOIN available USING(sha) WHERE sha=?",(sha,)).fetchone()
class Queue:
    """Simulated client around exact body/receipt fixture returned by JS SQL."""
    def __init__(self,a,packets,mode):
        self.a=a;self.pending=[dict(p) for p in packets];self.mode=mode;self.acks=0;self.fail=None
    def pull(self):return {"mode":self.mode,"packets":[dict(x) for x in self.pending[:4]]}
    def ack(self,shas):
        self.acks+=1
        for p in self.pending:
            if p["sha"] in shas:
                assert receipt(self.a,p["sha"]) is not None
                assert self.a.restore(p["sha"])==p["body"].encode()
        if self.fail=="before":raise ConnectionError("ACK not delivered")
        before=len(self.pending);self.pending=[p for p in self.pending if p["sha"] not in shas]
        n=before-len(self.pending)
        if self.fail=="after":raise ConnectionError("ACK reply lost")
        return {"status":"acknowledged","deleted":n}
class FakeResponse:
    def __init__(self,data,ctype="application/json"):
        self.data=data;self.status=200;self.headers=Message();self.headers["Content-Type"]=ctype
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,n):return self.data[:n]

class TestUnified(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=U.ROOT_168)
        self.root=Path(self.tmp.name);self.clock=Clock(OBS_END)
    def tearDown(self):self.tmp.cleanup()
    def archive(self,mode=C.SIM,**kw):
        prefix="sim-168-" if mode==C.SIM else "edge-168-"
        return U.UnifiedArchive(self.root/(prefix+"test.sqlite"),mode,LO,HI,clock=self.clock,**kw)
    def delayed(self,a,packets=LATE):return Queue(a,packets,U.MODE)
    def orig(self,a):return Queue(a,[P],C.MODE)
    def test_native_JS_SQL_pull_and_original_same_archive(self):
        a=self.archive();self.clock.value=E+30000
        o=self.orig(a);self.assertEqual(U.sync_original_once(a,o)["deleted"],1)
        self.assertEqual(a.temporal(E,self.clock.value)["state"],"PENDING_OR_MISSING_LATE")
        self.clock.value=OBS_END
        q=self.delayed(a);self.assertEqual(U.sync_delayed_once(a,q)["deleted"],2)
        out=a.temporal(E,self.clock.value)
        self.assertEqual(out["state"],"RECONCILED_OHLCV")
        self.assertEqual(out["volume_difference"],"33")
        self.assertTrue(out["edge_receipts_simulated"]);self.assertFalse(out["science_promoted"])
        self.assertFalse(out["provider_refetch_certified"])
        self.assertEqual(a.temporal(E,OBS_END-1)["state"],"PENDING_OR_MISSING_LATE")
        self.assertEqual(counts(a),(3,3))
        for p in LATE:
            stored=receipt(a,p["sha"])
            self.assertEqual(stored[1],C.late(p["body"].encode()).source_ms)
            self.assertEqual(stored[2:],(p["received_ms"],OBS_END))
            self.assertEqual(a.restore(p["sha"]),p["body"].encode())
        a=self.archive()
        self.assertEqual(a.temporal(E,OBS_END)["state"],"RECONCILED_OHLCV")
        self.assertEqual(a.restore(P["sha"]),P["body"].encode())
        print("NATIVE_CROSS_LANGUAGE",E,out["state"],out["volume_difference"],counts(a))
    def test_late_before_original(self):
        a=self.archive();q=self.delayed(a)
        U.sync_delayed_once(a,q)
        self.assertEqual(a.temporal(E,OBS_END)["state"],"MISSING_ORIGINAL")
        self.clock.value+=1000
        U.sync_original_once(a,self.orig(a))
        self.assertEqual(a.temporal(E,self.clock.value)["state"],"RECONCILED_OHLCV")
        self.assertEqual(a.temporal(E,OBS_END)["state"],"MISSING_ORIGINAL")
    def test_corrupt_batch_atomic(self):
        a=self.archive()
        for change in ({"sha":"0"*64},{"raw_bytes":1},{"lane":"other"},{"received_ms":OBS_END+1},{"extra":1}):
            q=self.delayed(a,[LATE[0],{**LATE[1],**change}])
            with self.assertRaises((ValueError,TypeError)):U.sync_delayed_once(a,q)
            self.assertEqual((counts(a),q.acks),((0,0),0))
    def test_commit_interruption_retry(self):
        a=self.archive();q=self.delayed(a);self.clock.fail_at=3
        with self.assertRaises(OSError):U.sync_delayed_once(a,q)
        self.assertEqual((counts(a),q.acks),((2,0),0))
        self.clock.value+=1000
        self.assertEqual(U.sync_delayed_once(a,q)["deleted"],2)
        self.assertEqual((counts(a),q.acks),((2,2),1))
        self.assertEqual(receipt(a,LATE[0]["sha"])[3],self.clock.value)
    def test_lost_ACK_before_and_retry_preserves_receipt(self):
        a=self.archive();q=self.delayed(a);q.fail="before"
        with self.assertRaises(ConnectionError):U.sync_delayed_once(a,q)
        stored=[receipt(a,p["sha"]) for p in LATE];q.fail=None;self.clock.value+=1000
        r=U.sync_delayed_once(a,q)
        self.assertEqual(r["deleted"],2);self.assertEqual(set(r["results"].values()),{"duplicate"})
        self.assertEqual([receipt(a,p["sha"]) for p in LATE],stored)
    def test_lost_ACK_reply_after_remote_mark(self):
        a=self.archive();q=self.delayed(a);q.fail="after"
        with self.assertRaises(ConnectionError):U.sync_delayed_once(a,q)
        self.assertEqual(counts(a),(2,2));self.assertEqual(len(q.pending),0)
        q.fail=None;self.assertEqual(U.sync_delayed_once(a,q)["received"],0)
    def test_retain_conflict_and_earlier_asof(self):
        a=self.archive();U.sync_original_once(a,self.orig(a))
        U.sync_delayed_once(a,self.delayed(a))
        early=self.clock.value;self.clock.value+=500
        p=LATE[0];d=json.loads(p["body"]);d["m1"][-1][-1]+=1
        raw=json.dumps(d,separators=(",",":")).encode()
        conflict=U.D.envelope(raw,p["lane"],p["received_ms"]+1,LO,HI)
        U.sync_delayed_once(a,self.delayed(a,[conflict]))
        self.assertEqual(a.temporal(E,self.clock.value)["state"],"LATE_CONFLICT")
        self.assertEqual(a.temporal(E,early)["state"],"RECONCILED_OHLCV")
        self.assertEqual(counts(a),(4,4))
    def test_expired_and_mode(self):
        a=self.archive();q=self.delayed(a);self.clock.value=HI+C.GRACE
        with self.assertRaises(ValueError):U.sync_delayed_once(a,q)
        self.assertEqual(q.acks,0)
        self.clock.value=OBS_END
        with self.assertRaises(ValueError):U.sync_delayed_once(a,U.DelayedTransport("b"*64))
        edge=self.archive(C.EDGE)
        with self.assertRaises(ValueError):U.sync_delayed_once(edge,self.delayed(edge))
        with self.assertRaises(ValueError):U.UnifiedArchive(C.PRIVATE/"sim-168-invalid.sqlite",C.SIM,LO,HI)
        with self.assertRaises(ValueError):a.append_qa(LATE[0]["body"].encode())
    def test_actual_HTTP_adapter_offline_contract(self):
        t=U.DelayedTransport("b"*64)
        fixture=json.dumps(FIXTURE["batch"],separators=(",",":")).encode()
        with patch.object(t._opener,"open",return_value=FakeResponse(fixture)) as op:
            self.assertEqual(t.pull(),FIXTURE["batch"])
            req=op.call_args.args[0]
            self.assertEqual(req.full_url,C.BASE+U.PATH+"/pull")
            self.assertEqual(req.get_method(),"GET")
            self.assertEqual(req.headers["Authorization"],"Bearer "+"b"*64)
            self.assertEqual(op.call_args.kwargs["timeout"],4)
        with patch.object(t._opener,"open",return_value=FakeResponse(b'{"status":"acknowledged","deleted":2}')) as op:
            self.assertEqual(t.ack(FIXTURE["expected"])["deleted"],2)
            req=op.call_args.args[0]
            self.assertEqual(req.full_url,C.BASE+U.PATH+"/ack")
            self.assertEqual(req.get_method(),"POST");self.assertEqual(json.loads(req.data),{"sha":FIXTURE["expected"]})
        for raw in (b" "* (U.MAX_REPLY+1),b'{"mode":"a","mode":"b"}'):
            with patch.object(t._opener,"open",return_value=FakeResponse(raw)):
                with self.assertRaises(ValueError):t.pull()
        with patch.object(t._opener,"open",return_value=FakeResponse(fixture,"text/html")):
            with self.assertRaises(ValueError):t.pull()

if __name__=="__main__":unittest.main(verbosity=2)
