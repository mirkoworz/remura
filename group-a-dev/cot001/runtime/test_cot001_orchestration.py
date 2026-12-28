"""New orchestration tests only: deterministic synthetic data, no live market DB or API."""
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import date,timedelta
import sqlite3

import cot001_records as rec
import cot001_dispatch as dispatch
import cot001_review as review
import cot001_launcher as launcher
import cot001_capture as cap
from cot001_price_audit import times,SECOND
from cot001_calendar import ROME
from cot001_qa import MONTHS
from test_cot001_runtime import CAL,SLOTS,CONF,JAN,quoted,cotrows,sample

PIN={"manifest_sha256":"a"*64,"code_commit":"b"*40}
ROOT=Path("/srv/remura2/group-a-dev/cot001")
GATE_AT=rec.at(date(2027,1,30),9)
SUBS=("calendar","pre-attempt","pre","qa-window","post","gate","final")

def calendar_raw():
    raw="<h3>2027 Release Schedule</h3><p>3:30 p.m. Eastern time</p><table>"
    for i,name in enumerate(MONTHS,1):
        cells=[str(r["release_date"].day)+("*" if r["mapping_basis"]=="unmapped_holiday" else "")
               for r in CAL["rows"] if r["release_date"].year==2027 and r["release_date"].month==i]
        raw+="<tr><td>"+name+"</td>"+"".join("<td>"+x+"</td>" for x in cells)+"</tr>"
    return (raw+"</table>").encode()

def fake_fetch(raw):
    return lambda:(raw,{"http_status":200,"source_url":rec.URL,"http_date":"synthetic","observed_us":rec.clock()})

def setup(root):
    for sub in SUBS:(root/sub).mkdir(mode=0o700)

def week(root,day,raw=None):
    monday=rec.monday(day)
    if (root/"calendar"/monday.isoformat()).exists():return
    t=rec.at(monday,7,30)
    with patch.object(rec,"clock",return_value=t):
        return rec.calendar_run(root/"calendar",monday,PIN,CAL,fetch=fake_fetch(calendar_raw() if raw is None else raw))

def pre_record(root,slot,payload):
    day=slot["decision_utc"].astimezone(ROME).date()
    week(root,day);sid=slot["release_date"].isoformat()
    _,b,_=times(day);lo,hi=dispatch.pre_window(day)
    with patch.object(rec,"clock",return_value=b-5*SECOND):
        a,_=rec.claim(root/"pre-attempt",sid,"pre-attempt",PIN,lo,hi)
    proof=rec.calendar_proof(root/"calendar",slot["decision_utc"],PIN,CAL)
    pins={"release":PIN,"calendar":proof,"attempt_sha256":rec.sha(rec.read(a/"attempt.json",65536))}
    with patch.object(cap,"now_us",return_value=b+100000):
        ok=cap.seal_capture(root/"pre",sid,payload,pins,b,b)
    if not ok:raise AssertionError("synthetic_capture")

def post_record(root,day,payload,slot=None):
    lo,hi=dispatch.post_window(day);t=lo+SECOND
    phase="feasibility" if slot is None else "confirmatory"
    key=day.isoformat() if slot is None else slot["release_date"].isoformat()
    parent=root/("qa-window" if slot is None else "post")
    with patch.object(rec,"clock",return_value=t):
        p,a=rec.claim(parent,key,phase+"-post",PIN,lo,hi)
        ok=rec.finish(p,a,rec.encode(payload),{"date":day.isoformat(),"phase":phase,"snapshot_started_us":t},hi)
    if not ok:raise AssertionError("synthetic_post")

def qa_fixture(root,nwindows=18,nslots=6):
    d=date(2027,1,4);days=[]
    while d<=date(2027,1,29):
        if dispatch.qa_day(d):days.append(d)
        d+=timedelta(days=1)
    for d in days[:nwindows]:post_record(root,d,cap.qa_window(quoted(d),d))
    for slot in JAN[:nslots]:
        _,p,_=sample(slot);pre_record(root,slot,p)
    with patch.object(rec,"clock",return_value=GATE_AT):
        return review.gate_run(root,SLOTS,PIN,CAL)

def db_fixture(path,slot):
    d=slot["decision_utc"].astimezone(ROME).date()
    rows=quoted(d)
    c=sqlite3.connect(path)
    c.executescript("""CREATE TABLE observations(source,instrument,series,event_at,available_at,received_at,revision,payload,synthetic);
       CREATE TABLE ctrader_sessions(session,source,instrument,started_us,subscribed_us,ended_us);
       CREATE TABLE ctrader_ticks(session,seq,received_us,source_timestamp_raw,source_ms,timestamp_state,bid_1e5,ask_1e5,spread_1e5,pre_ack);""")
    r=rows[0];c.execute("INSERT INTO ctrader_sessions VALUES (?,?,?,?,?,?)",(r[0],"ctrader_fp_live","EURUSD",*r[10:]))
    c.executemany("INSERT INTO ctrader_ticks VALUES (?,?,?,?,?,?,?,?,?,?)",[r[:10] for r in rows])
    c.executemany("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?)",[("cftc",r[1],r[0],*r[2:],0) for r in cotrows(slot)])
    c.commit();c.close()

class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.root=Path(self.temp.name);setup(self.root)
    def tearDown(self):self.temp.cleanup()
    def test_calendar_actual_week_and_no_fallback(self):
        d=date(2027,1,11)
        self.assertEqual(week(self.root,d)["status"],"verified_schedule")
        slot=JAN[0]
        self.assertTrue(rec.calendar_proof(self.root/"calendar",slot["decision_utc"],PIN,CAL)["verified"])
        later=slot["decision_utc"]+timedelta(days=7)
        self.assertFalse(rec.calendar_proof(self.root/"calendar",later,PIN,CAL)["verified"])
        with patch.object(rec,"clock",return_value=rec.at(d,7,30)):
            with self.assertRaises(FileExistsError):rec.calendar_run(self.root/"calendar",d,PIN,CAL,fetch=fake_fetch(calendar_raw()))
    def test_failed_calendar_attempt_sealed(self):
        d=date(2027,1,11)
        def fail():raise TimeoutError()
        with patch.object(rec,"clock",return_value=rec.at(d,7,30)):
            r=rec.calendar_run(self.root/"calendar",d,PIN,CAL,fetch=fail)
        self.assertEqual(r["status"],"fetch_failed");self.assertTrue(r["timely"])
        self.assertFalse(rec.calendar_proof(self.root/"calendar",JAN[0]["decision_utc"],PIN,CAL)["verified"])
    def test_calendar_changed_or_tampered(self):
        day=JAN[0]["decision_utc"].astimezone(ROME).date()
        altered=calendar_raw().replace(b"<td>4*</td>",b"<td>5*</td>",1)
        self.assertNotEqual(altered,calendar_raw())
        self.assertEqual(week(self.root,day,altered)["status"],"schedule_diff")
        self.assertFalse(rec.calendar_proof(self.root/"calendar",JAN[0]["decision_utc"],PIN,CAL)["verified"])
        p=self.root/"calendar"/rec.monday(day).isoformat()/"data.bin";p.write_bytes(calendar_raw())
        self.assertEqual(rec.calendar_proof(self.root/"calendar",JAN[0]["decision_utc"],PIN,CAL)["status"],"missing_or_invalid")
    def test_receipt_late_and_no_replay(self):
        day=date(2027,1,4);lo,hi=dispatch.post_window(day)
        with patch.object(rec,"clock",return_value=hi+1):
            with self.assertRaises(ValueError):rec.claim(self.root/"qa-window",day.isoformat(),"feasibility-post",PIN,lo,hi)
        with patch.object(rec,"clock",return_value=lo):
            p,a=rec.claim(self.root/"qa-window",day.isoformat(),"feasibility-post",PIN,lo,hi)
        with patch.object(rec,"clock",side_effect=[lo,hi+1]):
            self.assertFalse(rec.finish(p,a,b"{}",{},hi))
        with self.assertRaises(ValueError):rec.verified(p,"feasibility-post",day.isoformat(),PIN,lo,hi)
    def test_synthetic_dispatch_end_to_end(self):
        slot=JAN[0];day=slot["decision_utc"].astimezone(ROME).date()
        week(self.root,day);path=self.root/"fixture.sqlite";db_fixture(path,slot)
        _,b,c=times(day)
        with patch.object(rec,"clock",return_value=b),patch.object(cap,"now_us",return_value=b+100000),patch("cot001_snapshot.now_us",return_value=b+100000):
            self.assertEqual(dispatch.pre(self.root,path,CAL,SLOTS,PIN),"PRE_RECEIPT_SEALED")
            with self.assertRaises(FileExistsError):dispatch.pre(self.root,path,CAL,SLOTS,PIN)
        v,_=review.read_pre(self.root,slot,PIN,CAL)
        self.assertEqual(v["cot_status"],cap.PASS);self.assertNotIn("price_rows",v)
        with patch.object(rec,"clock",return_value=c+7*SECOND):
            self.assertEqual(dispatch.post(self.root,path,CAL,SLOTS,PIN),"QA_WINDOW_SEALED")
        v,_=review.read_post(self.root,day,PIN)
        self.assertTrue(v["all_support"]);self.assertNotIn("price_rows",v)
    def test_pre_activation_holds_confirmatory(self):
        day=CONF[0]["decision_utc"].astimezone(ROME).date()
        _,b,c=times(day)
        with patch.object(rec,"clock",return_value=b):
            self.assertEqual(dispatch.pre(self.root,"never_open",CAL,SLOTS,PIN),"HOLD_ACTIVATION")
        with patch.object(rec,"clock",return_value=c+7*SECOND):
            self.assertEqual(dispatch.post(self.root,"never_open",CAL,SLOTS,PIN),"HOLD_ACTIVATION")
        with self.assertRaises(ValueError):review.read_pre(self.root,CONF[0],PIN,CAL)
    def test_qa_pass_and_independent_replay(self):
        state,q=qa_fixture(self.root)
        self.assertEqual(state,"ACTIVE_CONFIRMATORY");self.assertEqual((q["support_windows"],q["cot_slots"]),(18,6))
        g,_=review.get_gate(self.root,PIN)
        self.assertTrue(review.activation_ok(self.root,PIN,CAL,SLOTS))
        self.assertEqual(review.review_qa(self.root,SLOTS,PIN,CAL,g["reviewed_us"]),g)
        self.assertFalse(review.activation_ok(self.root,{"wrong":"pin"},CAL,SLOTS))
    def test_qa_hold_and_no_late_activation(self):
        state,q=qa_fixture(self.root,17,6)
        self.assertEqual(state,"HOLD");self.assertFalse(review.activation_ok(self.root,PIN,CAL,SLOTS))
        with patch.object(rec,"clock",return_value=review.GATE_HI+1):
            with self.assertRaises(ValueError):review.gate_run(self.root,SLOTS,PIN,CAL)
    def test_qa_tampered_receipt_counts_failure(self):
        qa_fixture(self.root)
        (self.root/"qa-window"/"2027-01-04"/"data.bin").write_bytes(b"{}")
        g,_=review.get_gate(self.root,PIN)
        v=review.review_qa(self.root,SLOTS,PIN,CAL,g["reviewed_us"])
        self.assertEqual(v["state"],"HOLD");self.assertNotEqual(v,g)
        self.assertFalse(review.activation_ok(self.root,PIN,CAL,SLOTS))
    def test_final_premature_no_private_read(self):
        with patch.object(rec,"clock",return_value=rec.at(date(2027,12,30),10,0,6)),patch.object(review,"read_pre") as rd:
            with self.assertRaises(ValueError):review.mature_census(self.root,SLOTS,PIN,CAL)
            rd.assert_not_called()
    def test_final_mature_full_fixed_census(self):
        qa_fixture(self.root)
        for i,slot in enumerate(CONF):
            day,p,x=sample(slot,agree=i%2==0)
            pre_record(self.root,slot,p)
            # Pure synthetic: favorable confirmatory M1 routes, unfavorable M0-only.
            _,_,c=times(day)
            for row in x["price_rows"]:
                if row[2]>c-30*SECOND:
                    row[6]+=100 if i%2==0 else -100;row[7]+=100 if i%2==0 else -100
            post_record(self.root,day,{"slot":slot["release_date"].isoformat(),"phase":"confirmatory","price_rows":x["price_rows"]},slot)
        with patch.object(rec,"clock",return_value=rec.at(date(2027,12,30),10,3)):
            v=review.mature_census(self.root,SLOTS,PIN,CAL)
        self.assertEqual(len(v["census"]),87)
        self.assertEqual(v["results"]["common"],87)
        self.assertEqual(v["results"]["verdict"],"PASS_CONDITIONAL_PAPER_ONLY")
        self.assertEqual(v["results"]["m1_fills"],44);self.assertEqual(v["results"]["m0_only_fills"],43)
        self.assertEqual(v["frozen_calendar_holds"],9)
    def test_frozen_roster_exact(self):
        manifest={"files":{"pit/cftc_calendar_20261228.json":CAL["sha256"]}}
        _,slots=launcher.frozen_roster(ROOT,manifest)
        self.assertEqual(slots,SLOTS)
    def test_manifest_pin_and_wrong_digest(self):
        # Entire required set synthetic, no original code changes.
        import hashlib
        root=self.root/"code";root.mkdir()
        files={}
        for name in launcher.REQUIRED:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(name.encode())
            files[name]=hashlib.sha256(name.encode()).hexdigest()
        m={"schema":"COT001-release-v1","files":files,"code_commit":"b"*40,
           "prereg_commit":"60c4c9abb3856be8e4f86f4a6a9f4f3e916557a8","verified_utc":"2026-12-28T18:00:00Z"}
        raw=rec.encode(m);(root/"runtime/COT001-RELEASE-v1.json").write_bytes(raw)
        launcher.verify_manifest(root,rec.sha(raw))
        (root/"runtime/cot001_capture.py").write_text("different")
        with self.assertRaises(ValueError):launcher.verify_manifest(root,rec.sha(raw))

if __name__=="__main__":unittest.main()
