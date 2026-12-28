"""COT-001 synthetic adversarial tests; no data provider or live market data."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
import cot001_science as m

UTC=timezone.utc
CUTOFF=datetime(2026,12,28,12,tzinfo=UTC)
I="099741"
D="088691"
T=m.ADVANCED["tff"]
L=m.ADVANCED["legacy"]
S=m.ADVANCED["disagg"]


def dt(d):
    return datetime.combine(d,datetime.min.time(),UTC)


def payload(t,d,advanced=True,bias=0):
    oi=1000
    groups=m.GROUPS[t]
    cats={}
    for k,fields in groups.items():
        if k=="nonreportables":
            continue
        cats[k]={"long":50+bias,"short":40}
        if len(fields)==3:
            cats[k]["spreading"]=10
    totals={side:sum(v[side]+v.get("spreading",0) for v in cats.values()) for side in ("long","short")}
    cats["nonreportables"]={side:oi-totals[side] for side in ("long","short")}
    p={"dataset_id":m.IDS[t],"report_date":d.isoformat(),
       "availability_basis":"first_observed_public_api","source_url":m.HOST+m.IDS[t]+".json",
       "open_interest":oi,"market_name":"fixture","response_sha256":"a"*64}
    if advanced:
        p.update(schema="remura-cot-categories-v1",report_type="futures_only",
                 categories=cats,computed_reportable_totals=totals,quality_flags=[],
                 positions={f:cats[k][s] for k,fs in groups.items()
                            for f,s in zip(fs,("long","short","spreading"))})
    else:
        p.update(event_precision="day",
                 positions={f:cats[k][s] for k in m.BASE[t]
                            for f,s in zip(groups[k],("long","short"))})
    return p


def row(t,d,*,advanced=True,i=None,revision=0,received=None,available=None,raw=None,bias=0):
    s=m.ADVANCED[t] if advanced else "cot_"+t
    i=i or (D if t=="disagg" else I)
    r=received or dt(d)+timedelta(days=3,hours=1)
    a=available or r
    return (s,i,m.stamp(dt(d)),m.stamp(a),m.stamp(r),revision,
            json.dumps(payload(t,d,advanced,bias)) if raw is None else raw)


def selected(rows,cutoff=CUTOFF):
    return m.select_ordered(sorted(rows,key=lambda x:(x[0],x[1],x[2],x[5])),cutoff)[0]


def f(rows,t="tff",i=I,cutoff=CUTOFF):
    g=selected(rows,cutoff)
    return m.features(t,i,g.get((m.ADVANCED[t],i),[]),g,cutoff)


class Adapter(unittest.TestCase):
    def test_all_taxonomies_balance_and_legacy_separation(self):
        for t in m.IDS:
            with self.subTest(t=t):
                z=row(t,date(2026,12,8))
                v=f([z],t,z[1])
                self.assertEqual(v["status"],"descriptive_only")
                self.assertEqual(set(v["categories"]),set(m.GROUPS[t]))
                self.assertEqual(sum(v["categories"][k]["net"] for k in v["categories"]),0)
                self.assertFalse(v["prospective_eligible"])
        self.assertEqual(f([row("legacy",date(2026,12,8))],"legacy")["same_date_overlap"],"not_comparable_taxonomy")

    def test_future_payload_and_equal_cutoff_never_parsed(self):
        d=date(2026,12,8)
        orig=row("tff",d)
        future=row("tff",d,revision=1,received=CUTOFF+timedelta(seconds=1),raw="not json")
        exact=row("tff",date(2026,12,14),received=CUTOFF,raw="bad")
        self.assertEqual(f([orig]),f([orig,future,exact]))

    def test_historical_availability_not_backdated(self):
        r=row("tff",date(2006,6,13),received=datetime(2026,12,17,12,tzinfo=UTC))
        self.assertEqual(f([r],cutoff=datetime(2020,1,1,tzinfo=UTC))["status"],"missing")
        self.assertEqual(f([r])["first_observed_at"],"2026-12-17T12:00:00.000000+00:00")

    def test_latest_eligible_revision_and_future_mutation(self):
        d=date(2026,12,8)
        a=row("tff",d,bias=0)
        b=row("tff",d,revision=1,received=dt(d)+timedelta(days=4),bias=1)
        c=row("tff",d,revision=2,received=CUTOFF+timedelta(days=1),bias=20)
        self.assertEqual(f([a,b,c])["revision"],1)
        self.assertEqual(f([a,b,c]),f([a,b]))
        self.assertEqual(f([a,b],cutoff=dt(d)+timedelta(days=4))["revision"],0)

    def test_invalid_latest_revision_no_fallback(self):
        d=date(2026,12,8)
        v=f([row("tff",d),row("tff",d,revision=1,received=dt(d)+timedelta(days=4),raw="{}")])
        self.assertEqual(v["status"],"invalid_latest")
        self.assertEqual(v["categories"],{})

    def test_revision_hole_conflict_and_origin(self):
        d=date(2026,12,8)
        orig=row("tff",d)
        for rows in ([orig,row("tff",d,revision=2,received=dt(d)+timedelta(days=4))],
                     [orig,row("tff",d,revision=1,received=dt(d)+timedelta(days=3,hours=1))],
                     [row("tff",d,revision=1)],
                     [orig,orig]):
            self.assertEqual(f(rows)["status"],"invalid_latest")

    def test_bad_metadata_rejected(self):
        r=list(row("tff",date(2026,12,8)))
        for index,value in [(1,"bad"),(2,"2026-12-08T00:00:00Z"),
                            (3,"2026-12-01T00:00:00.000000+00:00"),(5,-1)]:
            v=r.copy();v[index]=value
            with self.assertRaises(ValueError):
                selected([tuple(v)])

    def test_payload_adversaries(self):
        d=date(2026,12,8)
        mutations=[
            lambda p:p.update(dataset_id=m.IDS["legacy"]),
            lambda p:p.update(report_type="options_and_futures"),
            lambda p:p.update(response_sha256="garbage"),
            lambda p:p.update(open_interest=True),
            lambda p:p["positions"].pop("dealer_positions_long_all"),
            lambda p:p["positions"].update(dealer_positions_long_all=True),
            lambda p:p["categories"]["dealer"].update(long=True),
            lambda p:p["categories"]["dealer"].update(long=51),
            lambda p:p["computed_reportable_totals"].update(long=1),
            lambda p:p.update(quality_flags=["unknown"]),
            lambda p:p.update(report_date="2026-12-09"),
            lambda p:p.update(source_url="https://invalid.example"),
        ]
        for n,mut in enumerate(mutations):
            p=payload("tff",d);mut(p)
            with self.subTest(n=n):
                self.assertEqual(f([row("tff",d,raw=json.dumps(p))])["status"],"invalid_latest")
        for raw in ('{"x":1,"x":2}','{"x":NaN}'):
            self.assertEqual(f([row("tff",d,raw=raw)])["status"],"invalid_latest")

    def test_recomputed_oi_balance_catches_consistent_tampering(self):
        d=date(2026,12,8)
        p=payload("tff",d)
        p["categories"]["nonreportables"]["long"]-=1
        p["positions"]["nonrept_positions_long_all"]-=1
        z=f([row("tff",d,raw=json.dumps(p))])
        self.assertEqual(z["invalid_reasons"],{"open_interest_balance":1})

    def test_invalid_prior_never_bridged(self):
        a,b,c=(date(2026,11,x) for x in (10,17,24))
        v=f([row("tff",a),row("tff",b,raw="bad"),row("tff",c)])
        self.assertIsNone(v["cadence"])
        self.assertIsNone(v["categories"]["dealer"]["delta_net"])

    def test_nominal_cadence_hole_and_transition(self):
        self.assertEqual(m.cadence(date(2026,12,8),date(2026,12,14)),"documented_transition")
        self.assertEqual(m.cadence(date(2026,12,14),date(2026,12,16)),"nominal_twice_weekly")
        self.assertEqual(m.cadence(date(2026,12,16),date(2026,12,21)),"nominal_twice_weekly")
        self.assertIsNone(m.cadence(date(2026,12,14),date(2026,12,21)))
        self.assertIsNone(m.cadence(date(2026,11,10),date(2026,11,24)))
        a,b=date(2026,12,14),date(2026,12,16)
        z=f([row("tff",a),row("tff",b,bias=10)])
        self.assertAlmostEqual(z["categories"]["dealer"]["delta_net_oi_pp_per_day"],0.5)
        self.assertEqual(z["interval_days"],2)

    def test_rank_26_prior_not_current_ties_and_gap(self):
        start=date(2026,5,5)
        days=[start+timedelta(days=7*k) for k in range(27)]
        rows=[row("tff",d) for d in days]
        self.assertEqual(f(rows)["categories"]["dealer"]["percentile_26_prior_reports"],50.0)
        high=rows[:-1]+[row("tff",days[-1],bias=1)]
        self.assertEqual(f(high)["categories"]["dealer"]["percentile_26_prior_reports"],100.0)
        self.assertIsNone(f(rows[1:])["categories"]["dealer"]["percentile_26_prior_reports"])
        self.assertIsNone(f(rows[:5]+rows[6:])["categories"]["dealer"]["percentile_26_prior_reports"])
        bad=rows[:5]+[row("tff",days[5],raw="bad")]+rows[6:]
        self.assertIsNone(f(bad)["categories"]["dealer"]["percentile_26_prior_reports"])

    def test_peer_freshness_two_reports_and_mismatch(self):
        a,b,c=date(2026,12,14),date(2026,12,16),date(2026,12,21)
        rows=[row("tff",a),row("tff",a,advanced=False),
              row("tff",b,advanced=False),row("tff",c,advanced=False)]
        z=f(rows)
        self.assertEqual(z["freshness"]["peer_status"],"lagging_observed_peer")
        self.assertEqual(z["freshness"]["peer_reports_ahead"],2)
        self.assertEqual(z["same_date_overlap"],"same_date_overlap_match")
        self.assertFalse(z["prospective_eligible"])
        rows[1]=row("tff",a,advanced=False,bias=5)
        self.assertEqual(f(rows)["same_date_overlap"],"overlap_mismatch")
        self.assertEqual(f(rows+[row("legacy",a)],"legacy")["same_date_overlap"],"not_comparable_taxonomy")
        self.assertEqual(f(rows+[row("legacy",a)],"legacy")["freshness"]["peer_reports_ahead"],2)

    def test_coverage_known_peer_date_and_nonstandard_interval(self):
        dates=[date(2026,11,x) for x in (10,17,24)]
        j=m.CODES["tff"][1]
        rows=[row("tff",dates[0]),row("tff",dates[2])]+[row("tff",d,i=j) for d in dates]
        z=f(rows)
        self.assertEqual(z["coverage"]["same_taxonomy_peer_dates_absent_in_span"],1)
        self.assertEqual(z["coverage"]["nonstandard_intervals"],1)
        self.assertIsNone(z["cadence"])

    def test_history_overlap_mismatch_not_hidden_by_latest_agreement(self):
        dates=[date(2026,11,x) for x in (10,17,24)]
        rows=[row("tff",d) for d in dates]
        rows += [row("tff",d,advanced=False,bias=1 if k==0 else 0) for k,d in enumerate(dates)]
        z=f(rows)
        self.assertEqual(z["same_date_overlap"],"same_date_overlap_match")
        self.assertEqual(z["overlap_history"],{"shared_report_dates":3,"comparable":True,
                                             "matched":2,"mismatched":1,"invalid_pair":0})
        legacy=f(rows+[row("legacy",d) for d in dates],"legacy")
        self.assertFalse(legacy["overlap_history"]["comparable"])
        self.assertEqual(legacy["overlap_history"]["matched"],0)

    def test_missing_and_invalid_peer_not_current(self):
        d=date(2026,12,14)
        z=f([row("tff",d)])
        self.assertEqual(z["freshness"]["peer_status"],"peer_missing")
        z=f([row("tff",d),row("tff",d,advanced=False,raw="bad")])
        self.assertEqual(z["freshness"]["peer_status"],"peer_latest_invalid")
        self.assertFalse(z["prospective_eligible"])

    def test_same_date_peer_not_calendar_certification(self):
        d=date(2026,12,14)
        z=f([row("tff",d),row("tff",d,advanced=False)])
        self.assertEqual(z["freshness"]["peer_status"],"same_date_peer")
        self.assertEqual(z["calendar_status"],"not_certified")
        self.assertFalse(z["prospective_eligible"])


class SQLite(unittest.TestCase):
    def test_readonly_filtered_snapshot_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.sqlite"
            c=sqlite3.connect(p)
            c.execute("CREATE TABLE observations(source TEXT,instrument TEXT,series TEXT,event_at TEXT,available_at TEXT,received_at TEXT,revision INTEGER,payload TEXT,synthetic INTEGER)")
            d=date(2026,12,14)
            orig=row("tff",d)
            future=row("tff",d,revision=1,received=CUTOFF,raw="future broken")
            for src,synth,v in [("cftc",0,orig),("cftc",0,future),("cftc",1,row("tff",d,raw="invalid")),("other",0,row("tff",d,raw="invalid"))]:
                s,i,e,a,r,rev,raw=v
                c.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)",(src,i,s,e,a,r,rev,raw,synth))
            c.commit();c.close()
            before=hashlib.sha256(p.read_bytes()).digest()
            report=m.report(p,CUTOFF)
            self.assertEqual(report["eligible_rows"],1)
            self.assertEqual(m.summary(report)["valid_latest"],1)
            self.assertEqual(len(report["markets"]),28)
            self.assertFalse(report["prices_or_outcomes_read"])
            self.assertEqual(before,hashlib.sha256(p.read_bytes()).digest())
            self.assertEqual(m.report(p,datetime(2006,1,1,tzinfo=UTC))["eligible_rows"],0)

    def test_bad_noncanonical_metadata_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.sqlite"
            c=sqlite3.connect(p)
            c.execute("CREATE TABLE observations(source TEXT,instrument TEXT,series TEXT,event_at TEXT,available_at TEXT,received_at TEXT,revision INTEGER,payload TEXT,synthetic INTEGER)")
            c.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                ("cftc",I,T,"2026-12-14T00:00:00Z","2026-12-17T00:00:00.000000+00:00","2026-12-17T00:00:00.000000+00:00",0,"{}",0))
            c.commit();c.close()
            with self.assertRaises(ValueError):
                m.report(p,CUTOFF)


if __name__=="__main__":
    unittest.main(verbosity=2)
