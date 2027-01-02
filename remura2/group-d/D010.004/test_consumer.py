"""New version-bound end-to-end integration, no actual network or provider data."""
import json,sys,tempfile,sqlite3,hashlib
from pathlib import Path
from unittest.mock import patch
import consumer_164 as C
import unified_consumer_168 as U
import tv_combined_canary_170 as CTRL
from codec_transport_158 import verify
from fixtures import body,LO,HI,V,SCHEMA
from footprint_codec_156 import legacy
from fixtures import ROWS

work=Path(sys.argv[1])
p=json.loads((work/"pulled.json").read_text())
f=json.loads((work/"fixtures.json").read_text())
def sha(b): return hashlib.sha256(b).hexdigest()
class MockPull:
    def __init__(self,a,b):self.a=a;self.b=b;self.acks=[]
    def pull(self):return self.b
    def ack(self,shas):
        for s in shas:
            item=next(i for i in self.b["packets"] if i["sha"]==s)
            assert self.a.restore(s)==item["body"].encode()
            with self.a.read() as c:
                assert c.execute("SELECT durable_ms FROM available WHERE sha=?",(s,)).fetchone()
        self.acks.append(shas)
        return {"status":"acknowledged","deleted":len(shas)}
def counts(a):
    with a.read() as c:return tuple(c.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in ("raw_records","available"))
def expect_error(fn,errors=(ValueError,C.old.Reject,sqlite3.Error)):
    try:fn()
    except errors:return
    raise AssertionError("unexpected acceptance")
passes=[]
def test(name,fn):
    fn();passes.append(name);print("PASS",name)
with tempfile.TemporaryDirectory(dir=work.resolve()) as tmp:
    root=Path(tmp);private=root/"delayed-168";private.mkdir(mode=0o700)
    def archive(name):
        return U.UnifiedArchive(private/("sim-168-"+name+".sqlite"),C.SIM,LO,HI,clock=lambda:p["now"],floor=0)
    with patch.object(C,"PRIVATE",root),patch.object(U,"ROOT_168",private),patch("urllib.request.OpenerDirector.open",side_effect=AssertionError("network forbidden")):
        def identity():
            assert C.RELEASE==V and CTRL.load_unified() is U
            for q in p["original"]["packets"]:
                b=q["body"].encode();v=verify(b,q["sha"])
                assert v.raw_sha==sha(b)==q["sha"] and v.row_sha==q["row_sha"] and v.meta.event.endswith(V)
            e=verify(p["original"]["packets"][0]["body"].encode(),p["original"]["packets"][0]["sha"])
            assert e.row_sha==sha(legacy(ROWS).encode()) and e.sent_rows==2
            assert e.meta.config_sha is not None
            for s in (f["legacy35"],f["error35"]):expect_error(lambda:verify(s.encode(),sha(s.encode())))
            for k in ("snapshot","configuration","event"):
                x=json.loads(f["original"][0])
                if k=="snapshot":x["snapshot"]["version"]="1.0.0-rc3.5"
                if k=="configuration":x["configuration"]["indicator_version"]="1.0.0-rc3.5"
                if k=="event":x["snapshot"]["event_id"]=x["snapshot"]["event_id"].replace("rc3.6","rc3.5")
                s=json.dumps(x).encode()
                expect_error(lambda:verify(s,sha(s)))
        test("raw_and_row_sha_edge_python_match_all_4_rc36_and_reject_mixed",identity)
        def tags():
            a=archive("wrongtag")
            with a.transaction() as c:c.execute("UPDATE metadata SET tag='R2-NEW.164/codec1/immutable'")
            expect_error(lambda:archive("wrongtag"))
        test("legacy_archive_tag_cannot_be_reopened_as_rc36",tags)
        def old_mode():
            a=archive("oldmode")
            for lane,func,mode in [("original",U.sync_original_once,"XAG_RC35_CANARY_159"),("delayed",U.sync_delayed_once,"XAG_DELAYED_CANARY_168")]:
                q=MockPull(a,{**p[lane],"mode":mode})
                expect_error(lambda:func(a,q));assert q.acks==[] and counts(a)==(0,0)
        test("old_pull_modes_reject_no_raw_no_ack_both_lanes",old_mode)
        def mixed():
            a=archive("mixed")
            bad=f["legacy35"].encode()
            q=MockPull(a,{"mode":C.MODE,"packets":[p["original"]["packets"][0],{**p["original"]["packets"][0],"body":bad.decode(),"raw_bytes":len(bad),"sha":sha(bad)}]})
            expect_error(lambda:U.sync_original_once(a,q));assert counts(a)==(0,0) and q.acks==[]
        test("mixed_release_batch_atomic_no_ack",mixed)
        def integrity():
            a=archive("badsha")
            q=MockPull(a,{"mode":C.MODE,"packets":[p["original"]["packets"][0],{**p["original"]["packets"][1],"row_sha":"0"*64}]})
            expect_error(lambda:U.sync_original_once(a,q));assert counts(a)==(0,0) and not q.acks
        test("edge_row_sha_mismatch_no_ack_entire_batch",integrity)
        def chain():
            a=archive("chain")
            qo=MockPull(a,p["original"]);qd=MockPull(a,p["delayed"])
            assert U.sync_original_once(a,qo)["deleted"]==4
            assert U.sync_delayed_once(a,qd)["deleted"]==2
            assert counts(a)==(6,6)
            first=a.temporal(f["closes"][0],p["now"])
            assert first["event"].endswith(V) and first["state"]=="CONSISTENT_OHLCV"
            assert first["science_promoted"] is False
            assert a.temporal(f["closes"][0],p["now"]-1)["state"]=="MISSING_ORIGINAL"
            assert a.temporal(f["closes"][3],p["now"])["state"]=="ORIGINAL_DIAGNOSTIC"
            for po in p["original"]["packets"]:
                raw=a.restore(po["sha"]); assert raw==po["body"].encode()
                if json.loads(raw)["schema"]==SCHEMA:
                    assert json.loads(raw)["vwap_day"]==json.loads(po["body"])["vwap_day"]
            (work/"ack.json").write_text(json.dumps({"original":qo.acks[0],"delayed":qd.acks[0]}))
            print("actual SQLite archive bytes",a.path.stat().st_size)
        test("one_existing_archive_design_six_raw_full_commits_delayed_join_rc36_no_science",chain)
        def controller():
            cfg={"release":V,"armed":False,"from_ms":LO,"until_ms":HI,"normal_session_evidence":"PENDING","original_cost_evidence":"PENDING"}
            assert CTRL.window(cfg)==(LO,HI)
            expect_error(lambda:CTRL.window({**cfg,"release":"1.0.0-rc3.5"}))
            expect_error(lambda:CTRL.window({k:v for k,v in cfg.items() if k!="release"}))
            st=root/"state";st.mkdir(mode=0o700);CTRL.initialize(st,LO,HI)
            lane,_=CTRL.select(st,LO,HI,p["now"]);assert lane in CTRL.LANES
            CTRL.charge(st,lane,"pull",LO,HI,p["now"]//60000,p["now"])
            assert not CTRL.select(st,LO,HI,p["now"])[0]
            legacy_root=root/"old-state";legacy_root.mkdir(mode=0o700)
            with sqlite3.connect(legacy_root/CTRL.STATE) as db:
                db.execute("CREATE TABLE scope(id INTEGER,lo INTEGER,hi INTEGER,last_slot INTEGER,last_lane TEXT)")
                db.execute("INSERT INTO scope VALUES(1,?,?,-1,'delayed')",(LO,HI))
            (legacy_root/CTRL.STATE).chmod(0o600)
            expect_error(lambda:CTRL.select(legacy_root,LO,HI,p["now"]))
        test("controller_release_and_state_reject_old_same_window",controller)
print("PYTHON",len(passes),"PASS")
