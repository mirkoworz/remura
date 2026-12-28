"""New PIT and price quality tests only; no real returns."""
import hashlib
import unittest
from datetime import datetime,date,timedelta,timezone
from pathlib import Path
import tempfile
import sqlite3
import cot001_calendar as c
import cot001_price_audit as p

UTC=timezone.utc
SNAP=Path(__file__).with_name("cftc_calendar_20261228.json")


def cal():
    return c.load(SNAP,hashlib.sha256(SNAP.read_bytes()).hexdigest())


def planned():
    return next(s for s in c.roster(cal()) if s["roster_status"]=="planned")


def record(slot,series="cot_categories_tff_v1",lag_seconds=2400):
    t=slot["scheduled_utc"]+timedelta(seconds=lag_seconds)
    return dict(valid=True,series=series,instrument="099741",event=datetime.combine(slot["report_date"],datetime.min.time(),UTC),
                first_received=t,available=t,received=t)


class Calendar(unittest.TestCase):
    def test_schedule_and_scope(self):
        v=cal();s=c.summarize(v)
        self.assertEqual(s["scheduled_dates"],110)
        self.assertEqual(s["roster_slots"],103)
        self.assertEqual(sum(s["roster_status"].values()),103)
        self.assertEqual(s["confirmatory_planned"],87)
        self.assertEqual(s["feasibility_planned"],7)
        self.assertFalse(s["actual_publication_attested"])
        self.assertEqual(c.latest_schedule(v,datetime(2026,12,15,tzinfo=UTC))["status"],"calendar_not_yet_observed")
        self.assertEqual(c.latest_schedule(v,v["observed_at"])["status"],"calendar_not_yet_observed")
        self.assertEqual(c.latest_schedule(v,datetime(2028,1,1,12,tzinfo=UTC))["status"],"outside_snapshot_scope")

    def test_new_york_dst_and_rome_decision(self):
        self.assertEqual(c.release_at(date(2027,1,6)).hour,20)
        self.assertEqual(c.release_at(date(2027,7,7)).hour,19)
        self.assertEqual(c.release_at(date(2027,3,17)).hour,19)
        self.assertEqual(c.decision_at(date(2027,3,17)).hour,8) # US DST before EU
        self.assertEqual(c.decision_at(date(2027,4,2)).day,5)
        self.assertEqual(c.decision_at(date(2027,4,2)).hour,7)

    def test_holiday_no_mapping_and_no_bridge(self):
        s=[x for x in cal()["rows"] if x["release_date"]==date(2027,1,4)][0]
        self.assertIsNone(s["report_date"])
        first=c.roster(cal())[0]
        self.assertEqual(first["release_date"],date(2027,1,6))
        self.assertEqual(first["roster_status"],"calendar_hold_previous_or_gap")
        self.assertFalse(c.adjacent(date(2026,12,21),date(2026,12,28)))

    def test_digest_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"snap.json";f.write_bytes(SNAP.read_bytes()+b" ")
            with self.assertRaises(ValueError):
                c.load(f,hashlib.sha256(SNAP.read_bytes()).hexdigest())

    def test_schedule_current_after_observation(self):
        v=cal();s=c.latest_schedule(v,datetime(2026,12,28,21,tzinfo=UTC))
        self.assertEqual(s["slot"]["report_date"],date(2026,12,21))
        self.assertEqual(s["previous"]["report_date"],date(2026,12,16))

    def test_gate_valid_strict_and_identity(self):
        v=cal();s=planned();d=s["decision_utc"];a=record(s);p0=record(s["previous"]);b=record(s,"cot_tff")
        self.assertEqual(c.gate(v,s,d,a,p0,b,"same_date_overlap_match"),"planned_cot_availability_pass_only")
        self.assertEqual(c.gate(v,s,d+timedelta(seconds=1),a,p0,b,"same_date_overlap_match"),"hold_calendar_or_cutoff")
        self.assertEqual(c.gate(v,s,d,dict(a,received=d),p0,b,"same_date_overlap_match"),"hold_current_missing_late_or_identity")
        self.assertEqual(c.gate(v,s,d,dict(a,instrument="wrong"),p0,b,"same_date_overlap_match"),"hold_current_missing_late_or_identity")
        self.assertEqual(c.gate(v,s,d,a,p0,b,"overlap_mismatch"),"hold_base_overlap")
        self.assertEqual(c.gate(v,dict(s,report_date=date(2000,1,1)),d,a,p0,b,"same_date_overlap_match"),"hold_slot_not_in_frozen_roster")

    def test_gate_early_backfill_and_previous_revision(self):
        v=cal();s=planned();d=s["decision_utc"];a=record(s);p0=record(s["previous"]);b=record(s,"cot_tff")
        early=s["scheduled_utc"]-timedelta(seconds=1)
        self.assertEqual(c.gate(v,s,d,dict(a,first_received=early),p0,b,"same_date_overlap_match"),"hold_current_missing_late_or_identity")
        p0=dict(p0,received=s["scheduled_utc"],available=s["scheduled_utc"])
        self.assertEqual(c.gate(v,s,d,a,p0,b,"same_date_overlap_match"),"hold_previous_revision_not_known_before_current_release")


D=date(2026,12,22)
A,B,C=p.times(D)


def event(t,seq=1,session="s",bid=100000,ask=100002,spread=2,pre=0,ms=None):
    ms=t//1000 if ms is None else ms
    return (session,seq,t,ms,ms,"plausible_ms",bid,ask,spread,pre,A-50*p.SECOND,A-40*p.SECOND,None)


class QuoteAudit(unittest.TestCase):
    def test_state_partial_expiry_session_and_crossed(self):
        s=p.State();s.event(event(A-2*p.SECOND,bid=100000,ask=None,spread=None))
        self.assertFalse(s.ready(A))
        s.event(event(A-p.SECOND,seq=2,bid=None,ask=100002,spread=None))
        self.assertTrue(s.ready(A))
        self.assertFalse(s.ready(A+4*p.SECOND))
        s.event(event(A,seq=1,session="other",bid=None,ask=100002,spread=None))
        self.assertFalse(s.ready(A))
        s.event(event(A+p.SECOND,seq=2,session="other",bid=100003,ask=None,spread=None))
        self.assertFalse(s.ready(A+p.SECOND))
        self.assertEqual(s.count["crossed_reconstructed"],1)

    def test_invalid_source_timestamp_and_preack(self):
        s=p.State();s.event(event(A,pre=1))
        self.assertFalse(s.ready(A))
        s.event(event(A+p.SECOND,seq=2,ms=(A+p.SECOND)//1000+1))
        self.assertFalse(s.ready(A+p.SECOND))
        self.assertEqual(s.count["invalid_or_stale_event"],2)

    def test_no_fallback_gap_and_spread_conflict(self):
        s=p.State();s.event(event(A))
        s.event(event(A+p.SECOND,seq=3,bid=99999,ask=None,spread=None))
        self.assertFalse(s.ready(A+p.SECOND))
        self.assertEqual(s.count["sequence_break"],1)
        s.event(event(A+2*p.SECOND,seq=4,spread=1))
        self.assertFalse(s.ready(A+2*p.SECOND))
        self.assertEqual(s.count["spread_conflict"],1)

    def test_endpoint_window_no_pnl_and_complete_fixture(self):
        # Every 2 seconds, same session and sequenced. No price comparison.
        rows=(event(t,seq=j+1) for j,t in enumerate(range(A-2*p.SECOND,C+6*p.SECOND+1,2*p.SECOND)))
        x=p.audit_rows(rows,D)
        self.assertTrue(x["all_support"])
        self.assertFalse(x["prices_or_returns_exported"])
        self.assertEqual(x["coverage_proxy"],1.0)

    def test_equal_anchors_and_tied_entry_not_used(self):
        rows=[event(A,seq=1),event(B,seq=2),event(B+2*p.SECOND,seq=3),event(B+2*p.SECOND,seq=4),event(C+2*p.SECOND,seq=5)]
        r=p.audit_rows(rows,D)
        self.assertFalse(r["endpoints"]["baseline_start"])
        self.assertFalse(r["endpoints"]["entry"])
        self.assertTrue(r["endpoints"]["exit"])
        self.assertFalse(r["all_support"])

    def test_sqlite_readonly_scope(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"q.sqlite";db=sqlite3.connect(path)
            db.execute("CREATE TABLE ctrader_sessions(session TEXT,source TEXT,instrument TEXT,started_us INT,subscribed_us INT,ended_us INT)")
            db.execute("CREATE TABLE ctrader_ticks(session TEXT,seq INT,received_us INT,source_timestamp_raw INT,source_ms INT,timestamp_state TEXT,bid_1e5 INT,ask_1e5 INT,spread_1e5 INT,pre_ack INT)")
            for sess,source in (("s",p.SOURCE),("other","different")):
                db.execute("INSERT INTO ctrader_sessions VALUES(?,?,?,?,?,?)",(sess,source,p.INSTRUMENT,A-50*p.SECOND,A-40*p.SECOND,None))
                db.execute("INSERT INTO ctrader_ticks VALUES(?,?,?,?,?,?,?,?,?,?)",event(A,session=sess)[:10])
            db.commit();db.close()
            before=hashlib.sha256(path.read_bytes()).digest()
            x=p.audit(path,D,D+timedelta(days=1))
            self.assertEqual(x["events"],1)
            self.assertEqual(hashlib.sha256(path.read_bytes()).digest(),before)
            self.assertFalse(x["returns_calculated"])


if __name__=="__main__": unittest.main(verbosity=2)
