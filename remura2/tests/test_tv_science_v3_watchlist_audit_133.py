"""Read-only continuity tests; no production writes."""
import unittest
from engine.tv_science_v3_watchlist_audit_133 import summarize,feed_class,market_id,BAR
from collectors.tv_watchlist_131 import PRODUCTION_COHORT
from engine.tv_science_v3_pilot_audit import summarize as pilot_summarize

def row(s,c,delay=0):return (s,c,(c+delay)*1000,c+delay,1024,0,"remura.tv.flow.science.v3","x")

class Continuity(unittest.TestCase):
    def test_all_delayed_variants_and_legacy_classifier(self):
        for s in PRODUCTION_COHORT:
            expected=s.split(":")[0].endswith("_DL")
            self.assertEqual(feed_class(s)=="delayed",expected)
            self.assertEqual(pilot_summarize(s,0,[],lambda _:None)["feed_class"]=="delayed",expected)
    def test_gap_and_delay_separate(self):
        start=1000000000
        data=[row("FX:EURUSD",1000000),row("FX:EURUSD",1600000),
              row("CME_DL:6J1!",1000000,600000),row("CME_DL:6J1!",1300000,600000)]
        out=summarize(data,start,2000000000)
        self.assertEqual(out["candidate_missing_bars"],1)
        self.assertEqual(out["markets_seen"],2)
        f=next(x for x in out["feeds"] if x["symbol"]=="CME_DL:6J1!")
        self.assertEqual(f["close_to_edge_ms"]["median"],600000)
        self.assertEqual(f["candidate_missing_bars"],0)
    def test_aliases_not_merged_as_time_series(self):
        out=summarize([row("CME:6J1!",1000000),row("CME_DL:6J1!",1300000,600000)],1000000000,2000000000)
        self.assertEqual((out["markets_seen"],out["exact_feeds_seen"],out["candidate_missing_bars"]),(1,2,0))
    def test_non_grid_and_same_close_not_missing(self):
        out=summarize([row("FX:EURUSD",1000000),row("FX:EURUSD",1000000,2),row("FX:EURUSD",1400000)],1000000000,2000000000)
        self.assertEqual(out["candidate_missing_bars"],0)
        self.assertEqual(out["feeds"][0]["extra_same_close"],1)
        self.assertEqual(len(out["feeds"][0]["non_m5_transitions"]),1)
    def test_diagnostic_separate_from_full_schema(self):
        x=list(row("FX:EURUSD",1000000));x[6]="remura.tv.flow.science.v3.error"
        out=summarize([tuple(x)],1000000000,2000000000)
        self.assertEqual((out["full_schema_packets"],out["non_full_schema_packets"],out["markets_seen"]),(0,1,1))
        self.assertEqual(out["max_m5_packets_day"],14112)
    def test_stale_is_observational_age(self):
        x=summarize([row("FX:EURUSD",1000000),row("FX:GBPUSD",1800000)],1000000000,2000000000)
        self.assertEqual(x["stale_candidates"],["FX:EURUSD"])
        self.assertEqual(x["feeds"][0]["receipt_age_ms"],1000000)
    def test_bounds_and_unknown(self):
        with self.assertRaises(ValueError):summarize([],0,86400000001)
        with self.assertRaises(ValueError):summarize([row("FAKE:ABC",1000000)],1000000000,2000000000)
        with self.assertRaises(ValueError):summarize([row("FX:EURUSD",1000000)],1000000001,2000000000)
