"""Integration with actual native chart CSV; all queue/ACK operations simulated.
No HTTP request ever reaches Cloudflare, no production DB access.
"""
import csv
import hashlib
import json
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import consumer_164 as C
from codec_transport_158 import verify, wire_sha

SRC=C.ROOT/"private/tv-qa-163"
sys_path=C.ROOT/"stage-r2-new-161"
import sys
sys.path.insert(0,str(sys_path))
from verify_pine_161 import verify_csv

def data(name):
    with (SRC/name).open(encoding="utf-8-sig",newline="") as f:
        return [r["Messaggio"] for r in csv.DictReader(f)]

def native():
    metas={};wires=[]
    for msg in data("RC35-XAG-M5.csv"):
        _,typ,body=msg.split("|",2)
        if typ=="META":
            d=json.loads(body);metas[d["event_id"]]=d
        elif typ=="WIRE":wires.append(body.encode())
    result=[]
    for raw in wires:
        v=verify(raw,wire_sha(raw))
        result.append((raw,v,metas[v.meta.event]["observed_ms"]))
    return result

NATIVE=native()
LO=NATIVE[0][1].meta.close_ms
HI=NATIVE[-1][1].meta.close_ms+300000
LATE=[s.encode() for name in ("QA154B-XAG-M5.csv","QA152-XAG-M1.csv") for s in data(name)]
DELAY=HI-60000
class Clock:
    def __init__(self,value=DELAY):self.value=value;self.n=0;self.fail_at=None
    def __call__(self):
        self.n+=1
        if self.n==self.fail_at:raise OSError("simulated post-commit interruption")
        return self.value

def packet(index=0):
    raw,v,_=NATIVE[index]
    # SIMULATION only. These were chart logs, not actual Worker receipts.
    return {"body":raw.decode(),"sha":v.raw_sha,"raw_bytes":len(raw),
            "row_sha":v.row_sha,"received_ms":v.meta.close_ms+12000}

class Queue:
    def __init__(self,a,packets,*,lost=None,deleted=None,mode=C.MODE):
        self.a=a;self.pending=list(packets);self.called=0;self.lost=lost;self.deleted=deleted;self.mode=mode
    def pull(self):return {"mode":self.mode,"packets":self.pending[:4]}
    def ack(self,shas):
        self.called+=1
        for p in self.pending[:4]:
            if p["sha"] in shas:
                assert self.a.restore(p["sha"])==p["body"].encode()
                with self.a.read() as c:
                    assert c.execute("SELECT durable_ms FROM available WHERE sha=?",(p["sha"],)).fetchone()
        if self.lost=="before":raise ConnectionError("simulated lost ACK request")
        limit=len(shas) if self.deleted is None else self.deleted
        selected=set(shas[:limit])
        before=len(self.pending);self.pending=[p for p in self.pending if p["sha"] not in selected]
        n=before-len(self.pending)
        if self.lost=="after":raise ConnectionError("simulated lost ACK response")
        return {"status":"acknowledged","deleted":n}

def counts(a):
    with a.read() as c:
        return tuple(c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("raw_records","available"))

def compact(x):return json.dumps(x,separators=(",",":")).encode()
def altered(raw):
    x=json.loads(raw);sent=x["snapshot"]["sent_clock_ms"]
    old=f'"sent_clock_ms":{sent}'.encode()
    assert raw.count(old)==1
    return raw.replace(old,f'"sent_clock_ms":{sent+1}'.encode())

class TestConsumer(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=C.PRIVATE)
        self.dir=Path(self.tmp.name);self.clock=Clock()
    def tearDown(self):self.tmp.cleanup()
    def archive(self,mode=C.SIM,**kwargs):
        return C.Archive(self.dir/({C.SIM:"sim-",C.QA:"qa-",C.EDGE:"edge-"}[mode]+"test.sqlite"),
                         mode,LO,HI,clock=self.clock,**kwargs)
    def test_native_wire_all_queue(self):
        a=self.archive();p=[packet(i) for i in range(len(NATIVE))];q=Queue(a,p)
        received=deleted=0
        while q.pending:
            r=C.sync_once(a,q);received+=r["received"];deleted+=r["deleted"]
        self.assertEqual((received,deleted,counts(a)),(11,11,(11,11)))
        for x in p:self.assertEqual(a.restore(x["sha"]),x["body"].encode())
        self.assertEqual(a.temporal(LO,self.clock.value-1)["state"],"MISSING_ORIGINAL")
    def test_empty(self):
        a=self.archive();q=Queue(a,[])
        self.assertEqual(C.sync_once(a,q)["received"],0);self.assertEqual(q.called,0)
    def test_invalid_batch_atomic(self):
        for change in ({"row_sha":"0"*64},{"sha":"0"*64},{"raw_bytes":1},{"received_ms":LO-1},
                       {"unexpected":1},{"row_sha":None},{"received_ms":HI}):
            a=self.archive();q=Queue(a,[packet(),{**packet(1),**change}])
            with self.assertRaises((ValueError,C.old.Reject)):C.sync_once(a,q)
            self.assertEqual(q.called,0);self.assertEqual(counts(a),(0,0))
    def test_duplicate_batch(self):
        a=self.archive();q=Queue(a,[packet(),packet()])
        with self.assertRaises(ValueError):C.sync_once(a,q)
        self.assertEqual(counts(a),(0,0));self.assertEqual(q.called,0)
    def test_mode_and_grace(self):
        a=self.archive();q=Queue(a,[packet()],mode="PRODUCTION_INTERCLASS")
        with self.assertRaises(ValueError):C.sync_once(a,q)
        self.clock.value=HI+C.GRACE
        with self.assertRaises(ValueError):C.sync_once(a,q)
        self.assertEqual(q.called,0)
    def test_storage_floor(self):
        a=self.archive(floor=10**16);q=Queue(a,[packet()])
        with self.assertRaises(ValueError):C.sync_once(a,q)
        self.assertEqual(counts(a),(0,0));self.assertEqual(q.called,0)
    def test_db_locked(self):
        a=self.archive();q=Queue(a,[packet()])
        with a.transaction():
            with self.assertRaises(sqlite3.Error):C.sync_once(a,q)
        self.assertEqual(counts(a),(0,0));self.assertEqual(q.called,0)
    def test_raw_commit_interrupted_before_availability(self):
        a=self.archive();q=Queue(a,[packet()])
        self.clock.fail_at=3
        with self.assertRaises(OSError):C.sync_once(a,q)
        self.assertEqual(q.called,0);self.assertEqual(counts(a),(1,0))
        self.assertEqual(a.temporal(LO,self.clock.value)["state"],"MISSING_ORIGINAL")
        self.clock.value+=1000
        self.assertEqual(C.sync_once(a,q)["deleted"],1)
        self.assertEqual(counts(a),(1,1))
        self.assertEqual(a.temporal(LO,self.clock.value-1)["state"],"MISSING_ORIGINAL")
    def test_lost_ack_before_and_retry(self):
        a=self.archive();q=Queue(a,[packet()],lost="before")
        with self.assertRaises(ConnectionError):C.sync_once(a,q)
        self.assertEqual(counts(a),(1,1));self.assertEqual(len(q.pending),1)
        t=self.clock.value;self.clock.value+=1000;q.lost=None
        r=C.sync_once(a,q)
        self.assertEqual(list(r["results"].values()),["duplicate"])
        self.assertEqual(r["deleted"],1)
        self.assertEqual(a.temporal(LO,t)["sources"]["original"][0]["durable_ms"],t)
    def test_lost_ack_after_deletion(self):
        a=self.archive();q=Queue(a,[packet()],lost="after")
        with self.assertRaises(ConnectionError):C.sync_once(a,q)
        self.assertEqual(counts(a),(1,1));self.assertFalse(q.pending)
        self.assertEqual(C.sync_once(a,q)["received"],0)
    def test_ack_shortfall(self):
        a=self.archive();q=Queue(a,[packet(),packet(1)],deleted=1)
        self.assertTrue(C.sync_once(a,q)["ack_shortfall"]);self.assertEqual(counts(a),(2,2))
        self.assertEqual(C.sync_once(a,q)["deleted"],1);self.assertEqual(counts(a),(2,2))
    def test_original_conflict_append_and_asof(self):
        a=self.archive();q=Queue(a,[packet()]);C.sync_once(a,q)
        t=self.clock.value;raw=altered(NATIVE[0][0]);v=verify(raw,wire_sha(raw))
        self.clock.value+=1000
        p={**packet(),"body":raw.decode(),"sha":v.raw_sha,"raw_bytes":len(raw),"row_sha":v.row_sha}
        r=C.sync_once(a,Queue(a,[p]))
        self.assertEqual(list(r["results"].values()),["archived_conflict"])
        self.assertNotEqual(a.temporal(LO,t)["state"],"ORIGINAL_CONFLICT")
        self.assertEqual(a.temporal(LO,self.clock.value)["state"],"ORIGINAL_CONFLICT")
        self.assertEqual(counts(a),(2,2))
    def test_corruption_no_ack(self):
        a=self.archive();C.sync_once(a,Queue(a,[packet()]))
        with a.transaction() as c:c.execute("UPDATE raw_records SET compressed=?",(b"bad",))
        q=Queue(a,[packet()])
        with self.assertRaises((ValueError, C.zlib.error)):C.sync_once(a,q)
        self.assertEqual(q.called,0)
    def test_diagnostic(self):
        a=self.archive()
        raw=compact({"schema":"remura.tv.flow.science.v3.codec1.error","reason":"CORE_SIZE_LIMIT",
                     "symbol":C.SYMBOL,"event_id":C.event_id(LO),"bar_close_ms":LO})
        p={"body":raw.decode(),"sha":wire_sha(raw),"raw_bytes":len(raw),"row_sha":None,"received_ms":LO+12000}
        self.assertEqual(C.sync_once(a,Queue(a,[p]))["deleted"],1)
        self.assertEqual(a.temporal(LO,self.clock.value)["state"],"ORIGINAL_DIAGNOSTIC")
    def test_temporal_asof_and_conflicts(self):
        a=self.archive(C.QA)
        raw,v,obs=NATIVE[3];close=v.meta.close_ms
        a.ingest_log(raw,obs);first=self.clock.value
        late=[r for r in LATE if C.late(r).close==close]
        self.clock.value+=1000;a.append_qa(late[0])
        self.assertEqual(a.temporal(close,first)["state"],"PENDING_OR_MISSING_LATE")
        self.assertEqual(a.temporal(close,self.clock.value)["state"],"PENDING_OR_MISSING_LATE")
        self.clock.value+=1000;a.append_qa(late[1])
        self.assertEqual(a.temporal(close,self.clock.value)["state"],"CONSISTENT_OHLCV")
        x=json.loads(late[1]);x["m1"][-1][-1]+=1;self.clock.value+=1000;a.append_qa(compact(x))
        self.assertEqual(a.temporal(close,self.clock.value)["state"],"LATE_CONFLICT")
        self.assertEqual(a.restore(v.raw_sha),raw)
    def test_late_before_original(self):
        a=self.archive(C.QA);raw,v,obs=NATIVE[3];close=v.meta.close_ms
        for r in LATE:
            if C.late(r).close==close:a.append_qa(r)
        self.assertEqual(a.temporal(close,self.clock.value)["state"],"MISSING_ORIGINAL")
        self.clock.value+=1000;a.ingest_log(raw,obs)
        self.assertEqual(a.temporal(close,self.clock.value)["state"],"CONSISTENT_OHLCV")
    def test_bad_qa(self):
        a=self.archive(C.QA);x=json.loads(LATE[0])
        for bad in ({**x,"symbol":"OANDA:XAUUSD"},{**x,"observed_ms":x["bar_close_ms"]+1},
                    {**x,"contiguous":False},{**x,"extra":1}):
            with self.assertRaises(ValueError):a.append_qa(compact(bad))
        self.assertEqual(counts(a),(0,0))
    def test_private_modes(self):
        a=self.archive()
        with self.assertRaises(ValueError):C.Archive(a.path,C.SIM,LO+1,HI,clock=self.clock)
        path=self.dir/"sim-link.sqlite";path.symlink_to(a.path)
        with self.assertRaises(OSError):C.Archive(path,C.SIM,LO,HI,clock=self.clock)
        with self.assertRaises(ValueError):C.sync_once(self.archive(C.QA),Queue(a,[packet()]))
    def test_no_live_transport_sim(self):
        a=self.archive()
        with self.assertRaises(ValueError):C.sync_once(a,C.CandidateTransport("a"*64))
    def test_http_adapter_no_network(self):
        class Resp:
            status=200
            class H:
                def get_content_type(self):return "application/json"
                def get(self,k):return None
            headers=H()
            def __enter__(self):return self
            def __exit__(self,*args):return None
            def read(self,n):return b'{"mode":"XAG_RC35_CANARY_159","packets":[]}'
        class Opener:
            def open(self,req,timeout):
                assert req.full_url==C.BASE+C.PATH+"/pull"
                assert req.get_method()=="GET" and timeout==4
                assert req.get_header("Authorization")=="Bearer "+"a"*64
                return Resp()
        t=C.CandidateTransport("a"*64);t._opener=Opener()
        self.assertEqual(t.pull()["packets"],[])
        with self.assertRaises(ValueError):t._request("/v3/production/pull")

def replay():
    """Persistent QA archive, genuine native wires, not fake Worker delivery."""
    t=time.monotonic()
    evidence=verify_csv(SRC/"RC35-XAG-M5.csv")
    assert len(evidence)==len(NATIVE)==11
    a=C.Archive(C.PRIVATE/"qa-native-163.sqlite",C.QA,LO,HI)
    for raw,v,obs in NATIVE:a.ingest_log(raw,obs)
    late_new=late_duplicates=0
    for raw in LATE:
        r=a.append_qa(raw)
        if list(r.values())==["duplicate"]:late_duplicates+=1
        else:late_new+=1
    for raw,v,_ in NATIVE:assert a.restore(v.raw_sha)==raw
    for raw in LATE:assert a.restore(wire_sha(raw))==raw
    results=[a.temporal(v.meta.close_ms,C.now_ms()) for _,v,_ in NATIVE]
    states={}
    for r in results:states[r["state"]]=states.get(r["state"],0)+1
    assert states=={"PENDING_OR_MISSING_LATE":3,"CONSISTENT_OHLCV":5,"RECONCILED_OHLCV":3}
    assert all(not r["science_promoted"] for r in results)
    assert sum(int(r.get("volume_difference","0")) for r in results)==81
    assert all(a.temporal(v.meta.close_ms,v.meta.close_ms)["state"]=="MISSING_ORIGINAL" for _,v,_ in NATIVE)
    with a.read() as c:
        assert c.execute("PRAGMA quick_check").fetchone()==("ok",)
        assert c.execute("SELECT count(*) FROM raw_records WHERE edge_ms IS NOT NULL").fetchone()==(0,)
    out={"stage":"R2-NEW.164","native_originals":11,"native_footprint_rows_sent":sum(r["sent"] for r in evidence),
         "native_footprint_rows_total":sum(r["total"] for r in evidence),
         "native_footprint_prefixes_exact":sum(r["parity"]=="EXACT_SENT_PREFIX" for r in evidence),
         "late_log_records":len(LATE),"late_new_raw":late_new,"late_exact_sha_duplicates":late_duplicates,
         "archive_records":counts(a)[0],"states":states,"raw_restore_exact":True,
         "asof_at_bar_close_missing":11,"sha_row_source_ref_exact":True,"archive_bytes":a.path.stat().st_size,
         "runtime_seconds":round(time.monotonic()-t,3),"mode":a.mode,"no_cloud_calls":True,
         "results":results}
    return out

if __name__=="__main__":
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(TestConsumer)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():raise SystemExit(1)
    report=replay();report["tests_run"]=result.testsRun
    raw=(json.dumps(report,indent=2,sort_keys=True)+"\n").encode()
    path=C.PRIVATE/"native-replay-report.json"
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    print(json.dumps({**{k:v for k,v in report.items() if k!="results"},"report_sha":wire_sha(raw)}))
