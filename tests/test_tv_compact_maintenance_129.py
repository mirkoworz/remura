"""R2-NEW.129 explicit isolated validation; no network or production writes."""
import hashlib
import json
import random
import resource
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
from collectors import tradingview_science_v3 as v
from collectors import tradingview_science_v3_production_pull as bridge
from engine import tv_science_v3_live_compact as a
from engine import tv_science_v3_maintenance_129 as m
from engine import tv_science_v3_partitions as p
from engine.tv_watchlist_plan import CANDIDATES
from test_tradingview_science_v3 import fixture,raw,T

def packet(symbol,kind,cycle):
    root=symbol.rsplit(":",1)[1][:-2] if kind=="futures" else None
    x=fixture(symbol,kind,root,profile=f"profile-{cycle+1}")
    # High-size variable Unicode content; compressibility still fixture-specific.
    x["snapshot"]["pad"]=""
    gen=random.Random(symbol+str(cycle))
    x["snapshot"]["pad"]="".join(chr(gen.randrange(0x4e00,0x9fff)) for _ in range(36000-len(raw(x).decode())))
    body=raw(x)
    assert len(body.decode())==36000 and 100000<len(body)<=v.MAX_BODY
    sha=hashlib.sha256(body).hexdigest()
    assert v.validate(body).symbol==symbol
    return {"sha":sha,"received_ms":T+250,"body":body.decode(),"raw_bytes":len(body)}

class Queue:
    def __init__(self,items,fail=False):self.pending=list(items);self.fail=fail;self.acks=0;self.acked=set()
    def pull(self):return {"mode":"PRODUCTION_INTERCLASS","packets":self.pending[:bridge.BATCH]}
    def ack(self,digests):
        if self.fail:self.fail=False;raise OSError("lost ACK")
        assert [x["sha"] for x in self.pending[:len(digests)]]==digests
        self.pending=self.pending[len(digests):];self.acks+=len(digests);self.acked.update(digests)
        return {"status":"acknowledged","deleted":len(digests)}
def drain(archive,q):
    lat=[];busy=0
    while q.pending:
        start=time.monotonic()
        try:bridge.drain(archive,q)
        except sqlite3.OperationalError as ex:
            if "locked" not in str(ex).lower():raise
            busy+=1
            if busy>10:raise
            time.sleep(.05)
        lat.append((time.monotonic()-start)*1000)
    return {"drain_max_ms":round(max(lat,default=0),2),"busy_retries":busy}

def run():
    start=time.monotonic()
    with tempfile.TemporaryDirectory(prefix="tv-129-",dir=a.LIVE.parent) as tmp:
        base=Path(tmp);source=base/"live-snapshot.sqlite";a.create_file(source)
        with closing(p.opened(a.LIVE)) as s,closing(sqlite3.connect(source)) as d:s.backup(d)
        real=m.stage_bounded(source,base/"real",floor=v.FLOOR)
        with closing(p.opened(source)) as s:expected=p.digest_rows(s.execute(p.SELECT+" ORDER BY sha256"),verify=True)
        rr=real.maintenance_once(seconds=20,max_chunks=2)
        result=real.restore_bounded(base/"real-restored.sqlite",max_bytes=1024**3)
        assert result==expected
        # The rollback copy explicitly contributes to physical accounting.
        usage=m.measure(real,[source])
        assert usage["groups"]["rollback"][0]==source.stat().st_size
        try:real.restore_bounded(base/"refused.sqlite",max_bytes=16*v.RESERVE)
        except v.Reject as ex:assert ex.status==507
        else:raise AssertionError("restore budget")
        assert not (base/"refused.sqlite").exists()
        # Isolated fixture DB, distinct directory and no production transport.
        empty=base/"fixture-source.sqlite";v.Archive(empty,synthetic=False,floor=0)
        archive=m.stage_bounded(empty,base/"synthetic-fixtures",floor=0)
        cohort={symbol:(kind,) for symbol,kind in CANDIDATES.values()}
        packets=[packet(symbol,kind,cycle) for cycle in range(12) for symbol,kind in CANDIDATES.values()]
        assert len(packets)==588 and len(cohort)==49
        with patch.dict(bridge.COHORTS,{"PRODUCTION_INTERCLASS":cohort}):
            q=Queue(packets,fail=True)
            try:bridge.drain(archive,q)
            except OSError:pass
            else:raise AssertionError("lost ACK")
            assert len(q.pending)==588
            assert bridge.drain(archive,q)["results"][:8]==["duplicate"]*8
            first=drain(archive,q);assert q.acks==588
            # Interruption after pack publication, before ledger commit.
            try:
                with patch.object(m,"publish_switch",side_effect=RuntimeError("simulated interruption")):
                    archive.maintenance_once(seconds=30,max_chunks=1)
            except RuntimeError as ex:assert str(ex)=="simulated interruption"
            else:raise AssertionError("interruption")
            orphan=m.measure(archive)
            assert len(orphan["orphans"])==1 and orphan["groups"]["orphan"][0]>0
            recovery=archive.maintenance_once(seconds=30,max_chunks=1)
            assert sum(x["moved"] for x in recovery["runs"])==m.CHUNK and not recovery["storage"]["orphans"]
            # Concurrent new 49-symbol burst plus cold replay.
            new=[packet(symbol,kind,12) for symbol,kind in CANDIDATES.values()]
            q2=Queue(new);stats={};fail=[]
            def maintenance():
                try:stats["rotation"]=archive.maintenance_once(seconds=30,max_chunks=2)
                except BaseException as ex:fail.append(ex)
            th=threading.Thread(target=maintenance);th.start()
            concurrent=drain(archive,q2);th.join(90)
            assert not th.is_alive() and not fail,fail
            assert q2.acks==49
            dup=Queue(packets[:8])
            duplicate=bridge.drain(archive,dup)
            assert duplicate["results"]==["duplicate"]*8
            # Explicit native wrong cohort still rejects new symbols outside test override.
        with closing(archive.connect()) as c:
            n,unique,cold=c.execute("SELECT count(*),count(DISTINCT symbol),sum(cold_partition IS NOT NULL) FROM packets").fetchone()
            expected_digests={x[0] for x in c.execute("SELECT sha256 FROM packets")}
        assert n==637 and unique==49 and expected_digests=={x["sha"] for x in packets+new}
        restored=archive.restore_bounded(base/"fixture-restored.sqlite",max_bytes=1024**3)
        assert restored["rows"]==637
        with closing(p.opened(base/"fixture-restored.sqlite")) as c:
            assert {x[0] for x in c.execute("SELECT sha256 FROM packets")}==expected_digests
        physical=m.measure(archive,[base/"fixture-restored.sqlite"])
        # Small total cap refuses new work, existing data remains untouched.
        save=archive.total_cap;archive.total_cap=32*v.RESERVE
        try:archive.accept_many([(packets[0]["body"].encode(),(T+250)*1000)])
        except v.Reject as ex:assert ex.status==507
        else:raise AssertionError("physical budget")
        archive.total_cap=save
        report={"real_rows":expected["rows"],"real_roundtrip":result==expected,"real_maintenance":rr,
                "synthetic_markets":49,"synthetic_rows":637,"cold":cold,"full_chars":36000,
                "fixture_raw_bytes":sum(x["raw_bytes"] for x in packets+new),"lost_ack_replayed":True,
                "orphan_recovered":True,"orphan_bytes":orphan["groups"]["orphan"][0],"recovery":recovery,
                "concurrent":concurrent,"first":first,"rotation":stats["rotation"],"restore_rows":restored["rows"],
                "physical":physical,"restore_budget_refused":True,"physical_budget_refused":True,
                "elapsed_s":round(time.monotonic()-start,2),"rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
        print(json.dumps(report))
def targeted():
    from engine import tv_science_v3_storage_view as reader
    started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix="tv-129-tuned-",dir=a.LIVE.parent) as tmp:
        base=Path(tmp);source=base/"live-snapshot.sqlite";a.create_file(source)
        with closing(p.opened(a.LIVE)) as s,closing(sqlite3.connect(source)) as d:s.backup(d)
        real=m.stage_bounded(source,base/"real",floor=v.FLOOR)
        real_run=real.maintenance_once(seconds=20,max_chunks=2)
        with closing(p.opened(source)) as c:
            digest=c.execute("SELECT sha256 FROM packets ORDER BY received_us LIMIT 1").fetchone()[0]
        assert reader.get_packet(real.path,digest)==reader.get_packet(source,digest)
        before=reader.audit_symbol(source,"FX:EURUSD",limit=48);after=reader.audit_symbol(real.path,"FX:EURUSD",limit=48)
        for key in ("archive_count","sample_count","sample_integrity_or_audit_failures","checks","reasons","schema_counts","raw_bytes"):
            assert before[key]==after[key],key
        assert reader.read_storage(real.path)["mode"]=="compact"
        empty=base/"fixture-source.sqlite";v.Archive(empty,synthetic=False,floor=0)
        archive=m.stage_bounded(empty,base/"fixture",floor=0)
        cohort={symbol:(kind,) for symbol,kind in CANDIDATES.values()}
        packets=[packet(symbol,kind,cycle) for cycle in range(3) for symbol,kind in CANDIDATES.values()]
        new=[packet(symbol,kind,3) for symbol,kind in CANDIDATES.values()]
        with patch.dict(bridge.COHORTS,{"PRODUCTION_INTERCLASS":cohort}):
            q=Queue(packets);drain(archive,q);assert q.acks==147
            # Deliberately simulate the same crash at new chunk limit.
            try:
                with patch.object(m,"publish_switch",side_effect=RuntimeError("crash")):
                    archive.maintenance_once(seconds=30,max_chunks=1)
            except RuntimeError as ex:assert str(ex)=="crash"
            assert len(m.measure(archive)["orphans"])==1
            q2=Queue(new);stats={};fail=[];ready=threading.Event()
            switch=m.publish_switch
            def wrapped(*args,**kwargs):
                ready.set();return switch(*args,**kwargs)
            def rotate():
                try:stats["rotation"]=archive.maintenance_once(seconds=30,max_chunks=1)
                except BaseException as ex:fail.append(ex);ready.set()
            with patch.object(m,"publish_switch",side_effect=wrapped):
                th=threading.Thread(target=rotate);th.start()
                assert ready.wait(30)
                time.sleep(.015)
                concurrent=drain(archive,q2);th.join(90)
            assert not th.is_alive() and not fail,fail
            assert q2.acks==49 and stats["rotation"]["runs"][0]["moved"]==m.CHUNK
            assert stats["rotation"]["runs"][0]["switch_ms"]<750,stats
            with closing(archive.connect()) as c:
                cold={x[0] for x in c.execute("SELECT sha256 FROM packets WHERE cold_partition IS NOT NULL")}
            sample=[x for x in packets if x["sha"] in cold][:8]
            assert len(sample)==8
            dup=bridge.drain(archive,Queue(sample))
            assert dup["results"]==["duplicate"]*8
        restored=archive.restore_bounded(base/"restored.sqlite",max_bytes=1024**3)
        assert restored["rows"]==196
        with closing(p.opened(base/"restored.sqlite")) as c:
            assert {x[0] for x in c.execute("SELECT sha256 FROM packets")}=={x["sha"] for x in packets+new}
        assert not m.measure(archive)["orphans"]
        print(json.dumps({"chunk":m.CHUNK,"real_rows":before["archive_count"],"real_total":None,"real_rotation":real_run,"real_audit_equal":True,
            "fixture_markets":49,"fixture_rows":196,"recovered_cold":len(cold),"concurrent":concurrent,"rotation":stats["rotation"],
            "restored":restored["rows"],"cold_replay":True,"elapsed_s":round(time.monotonic()-started,2),
            "rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))
if __name__=="__main__":
    import sys
    targeted() if "--targeted" in sys.argv else run()
