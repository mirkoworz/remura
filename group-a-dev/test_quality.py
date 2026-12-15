import unittest
import sqlite3
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from quality import tick_quality, cot_features, report

def event(seq=1, received=10000000, src=10000, bid=100, ask=102,
          spread=2, pre=0, session="a", state="plausible_ms"):
    return session,seq,received,src,state,bid,ask,spread,pre

class ScienceTests(unittest.TestCase):
    def test_partial_not_spread(self):
        r=tick_quality([event(ask=None,spread=None)],11000000)
        self.assertEqual((r["bid_present"],r["same_event_spread"]),(1,0))
    def test_pre_ack_excluded(self):
        r=tick_quality([event(pre=1)],11000000)
        self.assertEqual((r["events"],r["pre_ack"],r["same_event_spread"]),(1,1,0))
    def test_crossed_and_invalid(self):
        r=tick_quality([event(ask=99,spread=-1),event(2,bid=0,spread=102)],11000000)
        self.assertEqual((r["crossed"],r["invalid_price"],r["same_event_spread"]),(1,1,0))
    def test_wrong_spread(self):
        self.assertEqual(tick_quality([event(spread=9)],11000000)["same_event_spread"],0)
    def test_gap_and_order(self):
        r=tick_quality([event(),event(3,received=80000000,src=9999)],81000000)
        self.assertEqual((r["sequence_gaps"],r["receive_gaps_over_60s"],
                          r["source_out_of_order"],r["source_stale_5s"]),(1,1,1,1))
    def test_session_boundary(self):
        r=tick_quality([event(),event(100,received=80000000,session="b")],81000000)
        self.assertEqual((r["sequence_gaps"],r["receive_gaps_over_60s"],r["observed_sessions"]),(0,0,2))
    def test_future_and_unverified(self):
        r=tick_quality([event(src=10001),event(2,state="missing",src=None)],11000000)
        self.assertEqual((r["source_future"],r["timestamp_other"]),(1,1))
    def test_empty(self):
        self.assertIsNone(tick_quality([],0)["last_event_age_seconds"])
    def test_cot_change_and_no_percentile(self):
        r=cot_features([(20,100),(30,100)])
        self.assertEqual((r["change"],r["normalized"],r["percentile"]),(10,0.3,None))
    def test_percentile_prior_only(self):
        self.assertEqual(cot_features([(10,100),(20,100),(20,100)],2)["percentile"],75)
    def test_invalid_cot(self):
        for p in [[(101,100)],[(0,0)],[(1.2,100)]]:
            with self.assertRaises(ValueError): cot_features(p)
    def test_asof_and_readonly(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"fixture.sqlite"
            c=sqlite3.connect(p)
            c.executescript("""CREATE TABLE observations(source,series,synthetic,instrument,event_at,available_at,received_at);
            CREATE TABLE ctrader_sessions(session,source,instrument);
            CREATE TABLE ctrader_ticks(session,seq,received_us,source_ms,timestamp_state,bid_1e5,ask_1e5,spread_1e5,pre_ack);""")
            t="2026-01-01T00:00:00.000000+00:00"
            f="2026-01-02T00:00:00.000000+00:00"
            c.executemany("INSERT INTO observations VALUES(?,?,?,?,?,?,?)",[
                ("cftc","cot_tff",0,"EUR",t,t,t),
                ("cftc","cot_tff",0,"EUR",t,f,f),
                ("cftc","cot_tff",1,"EUR",t,t,t)])
            c.commit(); c.close()
            before=p.read_bytes()
            r=report(p,datetime(2026,1,1,12,tzinfo=timezone.utc))
            self.assertEqual([x["rows"] for x in r["observations"]],[1,1])
            self.assertEqual(p.read_bytes(),before)
            self.assertFalse(r["trading_edge_validated"])

if __name__=="__main__": unittest.main()
