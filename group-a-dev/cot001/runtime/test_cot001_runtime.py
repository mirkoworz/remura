import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import date, datetime, timedelta, timezone
import sqlite3
import json

import cot001_capture as cap
import cot001_evaluator as ev
import cot001_qa as qa
import cot001_snapshot as snap
from cot001_calendar import load,roster,ROME,utc
from cot001_science import GROUPS, IDS, HOST, stamp
from cot001_price_audit import times,SECOND

PIT=Path("/srv/remura2/group-a-dev/cot001/pit")
SHA="4dc71e1db2a9ddcdd1f090aae4fb8f22176d6a1c2500be213f93220a90c59089"
CAL=load(PIT/"cftc_calendar_20261228.json",SHA)
SLOTS=roster(CAL)
CONF=[s for s in SLOTS if s["phase"]=="confirmatory" and s["roster_status"]=="planned"]
JAN=[s for s in SLOTS if s["phase"]=="feasibility" and s["roster_status"]=="planned"]

def quoted(d):
    a,b,c=times(d)
    return [["s",i,t,t//1000,t//1000,"plausible_ms",
             100000+(0 if t<b-30*SECOND else 10 if t<c-30*SECOND else 20),
             100001+(0 if t<b-30*SECOND else 10 if t<c-30*SECOND else 20),
             1,0,a-60*SECOND,a-59*SECOND,None]
            for i,t in enumerate(range(a-SECOND,c+6*SECOND+1,4*SECOND))]

def observation(slot,series,long,short):
    advanced=series=="cot_categories_tff_v1"
    allcats={k:dict(zip(("long","short","spreading"),[0]*len(fs))) for k,fs in GROUPS["tff"].items()}
    allcats["leveraged_money"].update(long=long,short=short)
    allcats["nonreportables"].update(long=100-long,short=100-short)
    cats=allcats if advanced else {k:{x:allcats[k][x] for x in ("long","short")}
                                  for k in ("asset_manager","leveraged_money")}
    fields={f:v for k,cat in cats.items() for f,v in zip(GROUPS["tff"][k],cat.values())}
    p={"dataset_id":IDS["tff"],"report_date":slot["report_date"].isoformat(),
       "availability_basis":"first_observed_public_api","source_url":HOST+IDS["tff"]+".json",
       "market_name":"SYNTHETIC Euro FX","response_sha256":"a"*64,"open_interest":100,"positions":fields}
    if advanced:p.update(schema="remura-cot-categories-v1",report_type="futures_only",
        categories=cats,computed_reportable_totals={"long":long,"short":short},quality_flags=[])
    else:p["event_precision"]="day"
    e=datetime.combine(slot["report_date"],datetime.min.time(),timezone.utc)
    r=slot["scheduled_utc"]+timedelta(seconds=30)
    return [series,"099741",stamp(e),stamp(r),stamp(r),0,json.dumps(p)]

def cotrows(slot,agree=True):
    rows=[observation(s,series,l,sh) for s,l,sh in ((slot["previous"],20,20),(slot,30 if agree else 10,20))
          for series in ("cot_categories_tff_v1","cot_tff")]
    return sorted(rows,key=lambda x:(x[0],x[1],x[2],x[5]))

def sample(slot,agree=True):
    d=slot["decision_utc"].astimezone(ROME).date()
    a,b,c=times(d);rows=quoted(d)
    pre=cap.capture_payload([r for r in rows if r[2]<b],cotrows(slot,agree),CAL,slot,True,slot["phase"]=="feasibility")
    return d,pre,{"price_rows":rows}

class RuntimeTests(unittest.TestCase):
    def test_blind_qa(self):
        d,p,post=sample(JAN[0])
        self.assertEqual(p["cot_status"],cap.PASS)
        self.assertNotIn("price_rows",p);self.assertNotIn("cot_rows",p)
        self.assertTrue(cap.qa_window(post["price_rows"],d)["all_support"])
        self.assertNotIn("marks",cap.qa_window(post["price_rows"],d))
    def test_agree_and_disagree(self):
        for agree in (True,False):
            _,p,post=sample(CONF[0],agree)
            v=ev.resolve(CAL,CONF[0],p,post)
            self.assertEqual((v["status"],v["gross_tenths"],v["m0"],v["m1"]),("filled",9,1,int(agree)))
    def test_missing_receipt_and_post_are_unknown(self):
        _,p,post=sample(CONF[0])
        self.assertEqual(ev.resolve(CAL,CONF[0],None,post)["status"],"unknown")
        self.assertEqual(ev.resolve(CAL,CONF[0],p,None)["status"],"unknown")
    def test_known_no_arm(self):
        _,p,post=sample(CONF[0]);p["calendar_verified"]=False
        self.assertEqual(ev.resolve(CAL,CONF[0],p,None)["status"],"known_zero")
    def test_prefix_replay_conflict(self):
        _,p,post=sample(CONF[0]);post["price_rows"][0][6]-=1
        self.assertEqual(ev.resolve(CAL,CONF[0],p,post)["reason"],"prefix_visibility_mismatch")
    def test_post_break_no_fill_not_zero(self):
        d,p,post=sample(CONF[0]);_,b,c=times(d)
        post["price_rows"]=[r for r in post["price_rows"] if not b<r[2]<=b+6*SECOND]
        self.assertEqual(ev.resolve(CAL,CONF[0],p,post)["status"],"unknown")
    def test_future_and_phase(self):
        d,p,post=sample(CONF[0])
        with self.assertRaises(ValueError):cap.capture_payload(post["price_rows"],cotrows(CONF[0]),CAL,CONF[0],True,False)
        with self.assertRaises(ValueError):cap.capture_payload(p["price_rows"],cotrows(CONF[0]),CAL,CONF[0],True,True)
    def test_crossed_and_source_ahead(self):
        d,p,post=sample(CONF[0]);_,b,_=times(d)
        bars=p["price_rows"]
        bars[-1][7]=bars[-1][6]-1;self.assertFalse(cap.quote_path(bars,d,True)["pre_support"])
        bars[-1][7]=bars[-1][6]+1;bars[-1][3]=bars[-1][4]=bars[-1][2]//1000+1
        self.assertFalse(cap.quote_path(bars,d,True)["pre_support"])
    def test_tied_earliest_not_executable(self):
        d,p,post=sample(CONF[0]);_,b,_=times(d)
        rows=post["price_rows"]
        i=next(i for i,r in enumerate(rows) if b+SECOND<r[2]<=b+6*SECOND)
        duplicate=list(rows[i]);rows.insert(i+1,duplicate)
        self.assertFalse(cap.quote_path(rows,d,False)["full_support"])
    def test_seal_exclusive_deadline_and_tamper(self):
        with TemporaryDirectory() as d:
            slot="2027-02-03";p={"slot":slot};pins={"fixture":"a"};t=1000000
            with patch.object(cap,"now_us",side_effect=[t,t+100]):
                self.assertTrue(cap.seal_capture(d,slot,p,pins,t,t))
            self.assertEqual(cap.open_capture(d,slot,pins,t),p)
            with patch.object(cap,"now_us",return_value=t):
                with self.assertRaises(FileExistsError):cap.seal_capture(d,slot,p,pins,t,t)
            Path(d,slot+".payload").write_text("{}")
            with self.assertRaises(ValueError):cap.open_capture(d,slot,pins,t)
        with TemporaryDirectory() as d:
            with patch.object(cap,"now_us",side_effect=[t,t+SECOND+1]):
                self.assertFalse(cap.seal_capture(d,slot,p,pins,t,t))
            with self.assertRaises(ValueError):cap.open_capture(d,slot,pins,t)
    def test_schedule_fresh_exact_and_mismatch(self):
        raw="<h3>2027 Release Schedule</h3><p>3:30 p.m. Eastern time</p><table>"
        for i,name in enumerate(qa.MONTHS,1):
            cells=[str(r["release_date"].day)+("*" if r["mapping_basis"]=="unmapped_holiday" else "")
                   for r in CAL["rows"] if r["release_date"].year==2027 and r["release_date"].month==i]
            raw+="<tr><td>"+name+"</td>"+"".join("<td>"+x+"</td>" for x in cells)+"</tr>"
        raw=(raw+"</table>").encode()
        c=CONF[0]["decision_utc"]
        self.assertTrue(qa.verify_schedule(raw,c-timedelta(days=1),c,CAL))
        self.assertFalse(qa.verify_schedule(raw,c-timedelta(days=8),c,CAL))
        self.assertFalse(qa.verify_schedule(raw,c,c,CAL))
        with self.assertRaises(ValueError):qa.verify_schedule(raw.replace(b"3:30",b"4:30"),c-timedelta(days=1),c,CAL)
    def test_qa_denominators(self):
        windows={date(2027,1,i).isoformat():{"all_support":True} for i in range(4,30) if date(2027,1,i).weekday()<5}
        slots={s["release_date"].isoformat():{"calendar_verified":True,"cot_status":cap.PASS} for s in JAN}
        observed=datetime(2027,1,31,20,tzinfo=ROME)
        self.assertEqual(qa.qa_gate(windows,slots,SLOTS,observed,True)["status"],"QA_PASS_PENDING_INDEPENDENT_ACTIVATION")
        for d in list(windows)[:3]:del windows[d]
        self.assertEqual(qa.qa_gate(windows,slots,SLOTS,observed,True)["status"],"HOLD")
        self.assertEqual(qa.qa_gate({},slots,SLOTS,observed,True)["status"],"HOLD")
    def test_maturity_and_census(self):
        last=CONF[-1]["decision_utc"]+timedelta(seconds=3606)
        self.assertFalse(ev.maturity_gate(last,CONF,True,True))
        self.assertFalse(ev.maturity_gate(last+timedelta(seconds=1),CONF,False,True))
        self.assertTrue(ev.maturity_gate(last+timedelta(seconds=1),CONF,True,True))
        days=[s["decision_utc"].astimezone(ROME).date() for s in CONF]
        rows=[(d,{"status":"unknown","common":False}) for d in days]
        out=ev.score(rows,days)
        self.assertEqual(out["verdict"],"HOLD");self.assertNotIn("point",out)
        with self.assertRaises(ValueError):ev.score(rows[:-1],days)
    def test_bootstrap_empty_weeks_and_threshold(self):
        w=[[100,100,1],[0,0,0]]*24
        out=ev.bootstrap(w,4)
        self.assertEqual(out,{"empty":0,"lower_m1":10.0,"lower_d":10.0,"pass":True})
        weak=ev.bootstrap([[10,2,1]]*48,2)
        self.assertFalse(weak["pass"])
    def test_sql_readonly_and_strict_snapshot_rows(self):
        with TemporaryDirectory() as d:
            path=Path(d)/"synthetic.sqlite"
            c=sqlite3.connect(path)
            c.executescript("""CREATE TABLE observations(source,instrument,series,event_at,available_at,received_at,revision,payload,synthetic);
              CREATE TABLE ctrader_sessions(session,source,instrument,started_us,subscribed_us,ended_us);
              CREATE TABLE ctrader_ticks(session,seq,received_us,source_timestamp_raw,source_ms,timestamp_state,bid_1e5,ask_1e5,spread_1e5,pre_ack);""")
            slot=JAN[0];day=slot["decision_utc"].astimezone(ROME).date()
            rows=quoted(day);r=rows[0]
            c.execute("INSERT INTO ctrader_sessions VALUES (?,?,?,?,?,?)",(r[0],"ctrader_fp_live","EURUSD",*r[10:]))
            c.executemany("INSERT INTO ctrader_ticks VALUES (?,?,?,?,?,?,?,?,?,?)",[r[:10] for r in rows])
            c.executemany("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?)",[("cftc",r[1],r[0],*r[2:],0) for r in cotrows(slot)])
            c.commit();c.close()
            _,b,_=times(day)
            with patch.object(snap,"now_us",side_effect=[b,b+300000]):
                p,started=snap.snapshot_candidate(path,CAL,slot,True)
            self.assertEqual(started,b);self.assertEqual(p["cot_status"],cap.PASS);self.assertTrue(p["pre_support"])
            with snap.connect(path) as c:
                with self.assertRaises(sqlite3.OperationalError):c.execute("DELETE FROM observations")

if __name__=="__main__":unittest.main()
