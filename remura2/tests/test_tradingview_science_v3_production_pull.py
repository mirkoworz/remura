"""Temporary fixture tests only; never use the live production archive."""
import hashlib
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from collectors import tradingview_science_v3 as v
from collectors import tradingview_science_v3_production_pull as bridge
from test_tradingview_science_v3 import fixture,raw,T

def packet(x=None):
    if x is None:x=fixture("FX:EURUSD")
    body=raw(x)
    return {"sha":hashlib.sha256(body).hexdigest(),"received_ms":T+250,"body":body.decode(),"raw_bytes":len(body)}

class Transport:
    def __init__(self,packets,mode="PRODUCTION_PILOT",failure=False):
        self.packets=packets;self.mode=mode;self.failure=failure;self.acks=[]
    def pull(self):return {"mode":self.mode,"packets":self.packets}
    def ack(self,digests):
        self.acks.append(digests)
        if self.failure:raise OSError("simulated network error after commit")
        return {"status":"acknowledged","deleted":len(digests)}

class Pull(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"test-fixture.sqlite"
        self.a=v.Archive(self.db,synthetic=False,floor=0)
    def rows(self):
        with closing(self.a.connect()) as c:return c.execute("SELECT sha256,received_us,compressed,raw_bytes FROM packets").fetchall()
    def test_roundtrip(self):
        p=packet();t=Transport([p])
        out=bridge.sync_once(self.a,t)
        self.assertEqual(out["acknowledged"],1)
        self.assertEqual(t.acks,[[p["sha"]]])
        digest,stamp,blob,size=self.rows()[0]
        self.assertEqual(stamp,p["received_ms"]*1000)
        self.assertEqual(v.restore(blob,size,digest),p["body"].encode())
    def test_empty(self):
        t=Transport([]);self.assertEqual(bridge.sync_once(self.a,t)["received"],0);self.assertFalse(t.acks)
    def test_wrong_mode(self):
        t=Transport([packet()],mode="REAL")
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks);self.assertFalse(self.rows())
    def test_synthetic_archive_rejected(self):
        a=v.Archive(Path(self.tmp.name)/"synthetic.sqlite",synthetic=True,floor=0)
        t=Transport([packet()])
        with self.assertRaises(ValueError):bridge.sync_once(a,t)
        self.assertFalse(t.acks)
    def test_wrong_cohort(self):
        t=Transport([packet(fixture("LAB:EURUSD"))])
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks);self.assertFalse(self.rows())
    def test_tamper_no_ack(self):
        p=packet();p["body"]+=" "
        t=Transport([packet(),p])
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks);self.assertFalse(self.rows())
    def test_wrong_sha(self):
        p=packet();p["sha"]="0"*64;t=Transport([p])
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks)
    def test_duplicate_batch(self):
        p=packet();t=Transport([p,p])
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks);self.assertFalse(self.rows())
    def test_network_failure_after_commit(self):
        p=packet();t=Transport([p],failure=True)
        with self.assertRaises(OSError):bridge.sync_once(self.a,t)
        self.assertEqual(len(self.rows()),1)
        retry=Transport([p])
        self.assertEqual(bridge.sync_once(self.a,retry)["results"],["duplicate"])
        self.assertEqual(len(self.rows()),1)
    def test_storage_floor_no_ack(self):
        a=v.Archive(self.db,synthetic=False,floor=10**18);t=Transport([packet()])
        with self.assertRaises(v.Reject):bridge.sync_once(a,t)
        self.assertFalse(t.acks);self.assertFalse(self.rows())
    def test_commit_precedes_ack(self):
        p=packet();owner=self
        class Check(Transport):
            def ack(self,digests):
                self_rows=owner.rows()
                assert len(self_rows)==1 and self_rows[0][0]==digests[0]
                return super().ack(digests)
        bridge.sync_once(self.a,Check([p]))
    def test_oversize_batch(self):
        t=Transport([packet()]*9)
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks)
    def test_sql_spool_capacity(self):
        source=(Path(__file__).resolve().parents[1]/"tradingview_science_v3_production_worker.mjs").read_text()
        sql=re.search(r'prepare\("(INSERT OR IGNORE INTO packets[^"]+)"\)',source).group(1)
        with sqlite3.connect(":memory:") as c:
            c.execute("CREATE TABLE packets(id INTEGER PRIMARY KEY, sha TEXT UNIQUE, received_ms INTEGER, body TEXT, raw_bytes INTEGER)")
            p=packet();params=(p["sha"],p["received_ms"],p["body"],p["raw_bytes"],1)
            self.assertEqual(c.execute(sql,params).rowcount,1)
            self.assertEqual(c.execute(sql,params).rowcount,0)
            self.assertEqual(c.execute(sql,("a"*64,p["received_ms"],p["body"],p["raw_bytes"],1)).rowcount,0)
            self.assertEqual(c.execute("SELECT count(*) FROM packets").fetchone()[0],1)
    def test_bad_receipt(self):
        p=packet();p["received_ms"]+=86400001
        t=Transport([p])
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks);self.assertFalse(self.rows())
    def test_worker_route_contract(self):
        source=(Path(__file__).resolve().parents[1]/"tradingview_science_v3_production_worker.mjs").read_text()
        for marker in ("CF-Connecting-IP","PRODUCTION_PILOT","/v3/production/ingest/","CORE_SIZE_LIMIT","env.INGEST_TOKEN===env.PULL_TOKEN"):
            self.assertIn(marker,source)
        self.assertNotIn("LAB:EURUSD",source)

    def test_interclass_roundtrip(self):
        packets=[packet(fixture("FX:EURUSD")),packet(fixture("NASDAQ:QQQ","fund")),packet(fixture("CME_MINI:NQ1!","futures","NQ")),packet(fixture("CME_MINI:MNQ1!","futures","MNQ"))]
        t=Transport(packets,mode="PRODUCTION_INTERCLASS")
        self.assertEqual(bridge.sync_once(self.a,t)["acknowledged"],4)
        self.assertEqual(len(self.rows()),4)
    def test_interclass_not_in_pilot(self):
        t=Transport([packet(fixture("NASDAQ:QQQ","fund"))])
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks)
    def test_interclass_wrong_type(self):
        t=Transport([packet(fixture("NASDAQ:QQQ","forex"))],mode="PRODUCTION_INTERCLASS")
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks)
    def test_interclass_wrong_feed(self):
        x=fixture("NASDAQ:QQQ","fund");x["chart"]["ticker_standard"]="NASDAQ:OTHER"
        t=Transport([packet(x)],mode="PRODUCTION_INTERCLASS")
        with self.assertRaises(ValueError):bridge.sync_once(self.a,t)
        self.assertFalse(t.acks)
    def test_interclass_no_russell_or_expiring_contract(self):
        for name,root in (("CME_MINI:RTY1!","RTY"),("CME_MINI:MNQ2!","MNQ")):
            t=Transport([packet(fixture(name,"futures",root))],mode="PRODUCTION_INTERCLASS")
            with self.assertRaises(v.Reject):bridge.sync_once(self.a,t)
            self.assertFalse(t.acks)

    def stream(self, count):
        rows = [packet(fixture("FX:EURUSD", profile=f"profile-{i+1}")) for i in range(count)]
        class Stream(Transport):
            def pull(self):
                return {"mode":self.mode, "packets":self.packets[:bridge.BATCH]}
            def ack(self,digests):
                self.packets = [p for p in self.packets if p["sha"] not in digests]
                return super().ack(digests)
        return Stream(rows)

    def test_adaptive_48(self):
        t = self.stream(48)
        for expected in [24,48]:
            r = bridge.drain(self.a,t)
            self.assertEqual((r["polls"],r["received"],r["acknowledged"]),(3,24,24))
            self.assertEqual(len(self.rows()),expected)
            self.assertFalse(r["ack_shortfall"] or r["storage_review"])
        self.assertEqual(len(t.packets),0)
        self.assertEqual(len(t.acks),6)
        for digest,_,blob,size in self.rows():
            self.assertEqual(hashlib.sha256(v.restore(blob,size,digest)).hexdigest(),digest)

    def test_sparse_traffic(self):
        for count in (0,1,7):
            t=self.stream(count)
            r=bridge.drain(self.a,t)
            self.assertEqual((r["polls"],r["acknowledged"]),(1,count))

    def test_deadline_prevents_another_batch(self):
        t=self.stream(17)
        times=iter([10,25])
        r=bridge.drain(self.a,t,clock=lambda:next(times))
        self.assertEqual((r["polls"],r["received"],len(t.packets)),(1,8,9))

    def test_partial_ack_stops(self):
        t=self.stream(12)
        t.ack=lambda ids:{"status":"acknowledged","deleted":2}
        r=bridge.drain(self.a,t)
        self.assertTrue(r["ack_shortfall"])
        self.assertEqual((r["polls"],len(self.rows())),(1,8))
        retry=self.stream(12)
        self.assertEqual(bridge.drain(self.a,retry)["results"],["duplicate"]*8+["archived"]*4)
        self.assertEqual(len(self.rows()),12)

    def test_sql_failure_rolls_back_whole_batch(self):
        t=self.stream(8)
        with closing(self.a.connect()) as c:
            c.execute("""CREATE TRIGGER test_fail BEFORE INSERT ON packets
                WHEN (SELECT count(*) FROM packets)=3 BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            bridge.drain(self.a,t)
        self.assertEqual(self.rows(),[])
        self.assertEqual(t.acks,[])

    def test_conflict_marked_in_batch(self):
        one=fixture()
        two=fixture()
        two["snapshot"]["ohlc"]["close"]=1.234
        t=Transport([packet(one),packet(two)])
        self.assertEqual(bridge.drain(self.a,t)["results"],["archived","archived_conflict"])
        with closing(self.a.connect()) as c:
            self.assertEqual(c.execute("select sum(identity_conflict) from packets").fetchone()[0],2)

    def test_commit_visible_for_full_batch(self):
        t=self.stream(8)
        ack=t.ack
        def visible(hashes):
            self.assertEqual(set(hashes),{row[0] for row in self.rows()})
            return ack(hashes)
        t.ack=visible
        self.assertEqual(bridge.drain(self.a,t)["acknowledged"],8)

    def test_batch_size_and_invalid_element(self):
        for entries in ([],[(raw(fixture()),1)]*9,[(raw(fixture()),1),(raw(fixture()),0)]):
            with self.assertRaises(ValueError):
                self.a.accept_many(entries)
        self.assertEqual(len(self.rows()),0)

    def test_per_market_audit(self):
        from engine.tv_science_v3_pilot_audit import cohort_report,report
        from test_tv_science_v3_pilot_audit import sample
        x=sample()
        y=fixture("NASDAQ:QQQ","fund")
        y["chart"].update(mintick=.01,volume=50)
        y["snapshot"]["footprint"]=x["snapshot"]["footprint"]
        for key in ("delta_qa","cvd","vwap_day","vwap_week"):
            y[key]=x[key]
        bridge.drain(self.a,Transport([packet(x),packet(y)],mode="PRODUCTION_INTERCLASS"))
        out=cohort_report(self.db)
        self.assertEqual([r["archive_count"] for r in out["markets"]],[1,1]+[0]*(len(bridge.COHORTS["PRODUCTION_INTERCLASS"])-2))
        self.assertEqual(sum(r["sample_integrity_or_audit_failures"] for r in out["markets"]),0)
        self.assertEqual(report(self.db)["symbol"],"FX:EURUSD")
        with self.assertRaises(ValueError):
            report(self.db,symbol="CME_MINI:RTY1!")
        with closing(self.a.connect()) as c:
            c.execute("update packets set config_sha256='wrong' where symbol='NASDAQ:QQQ'")
            c.commit()
        self.assertEqual(report(self.db,symbol="NASDAQ:QQQ")["sample_integrity_or_audit_failures"],1)

    def test_watchlist_exact_identities_and_raw_preservation(self):
        for exact,symbol in v.WATCHLIST_IDENTITIES.items():
            kind="fund" if symbol.endswith(":QQQ") else "futures"
            root=None if kind=="fund" else symbol.split(":")[1][:-2]
            x=fixture(symbol,kind,root)
            session="24h" if kind=="fund" else "regular"
            x["snapshot"].update(symbol=exact,event_id=f"{exact}|{session}|5|{T}|profile-1|{v.PINE}")
            x["configuration"]["symbol"]=exact
            x["clock"]["chart_session"]=session
            p=packet(x);t=Transport([p],mode="PRODUCTION_INTERCLASS")
            self.assertEqual(bridge.sync_once(self.a,t)["acknowledged"],1)
            self.assertEqual(bridge.cohort_packet(raw(x),"PRODUCTION_INTERCLASS").symbol,symbol)
            with self.assertRaises(ValueError):bridge.cohort_packet(raw(x),"PRODUCTION_PILOT")
            with closing(self.a.connect()) as c:
                stored=c.execute("SELECT event_id,sha256,compressed,raw_bytes FROM packets WHERE symbol=?",(symbol,)).fetchone()
            self.assertEqual(stored[0],x["snapshot"]["event_id"])
            self.assertEqual(v.restore(stored[2],stored[3],stored[1]),raw(x))
            x["chart"]["ticker_standard"]=symbol.split(":")[0]+":OTHER"
            with self.assertRaises((ValueError,v.Reject)):bridge.cohort_packet(raw(x),"PRODUCTION_INTERCLASS")
    def test_unobserved_modifier_rejected(self):
        x=fixture("BATS:QQQ","fund")
        modified='={"session":"regular","symbol":"BATS:QQQ"}'
        x["snapshot"].update(symbol=modified,event_id=f"{modified}|regular|5|{T}|profile-1|{v.PINE}")
        x["configuration"]["symbol"]=modified
        with self.assertRaises(ValueError):bridge.cohort_packet(raw(x),"PRODUCTION_INTERCLASS")

    def test_six_fx_candidates_only_in_interclass(self):
        names=["FX:GBPUSD","FX:AUDUSD","FX:NZDUSD","FX:USDJPY","FX:USDCAD","FX:USDCHF"]
        packets=[packet(fixture(symbol,"forex")) for symbol in names]
        self.assertEqual(bridge.sync_once(self.a,Transport(packets,mode="PRODUCTION_INTERCLASS"))["acknowledged"],6)
        for symbol in names:
            with self.assertRaises(ValueError):bridge.cohort_packet(raw(fixture(symbol)),"PRODUCTION_PILOT")
            with self.assertRaises(ValueError):bridge.cohort_packet(raw(fixture(symbol,"stock")),"PRODUCTION_INTERCLASS")
        with self.assertRaises(ValueError):bridge.cohort_packet(raw(fixture("OANDA:GBPUSD")),"PRODUCTION_INTERCLASS")
    def test_capacity_scenarios_preserve_reserve(self):
        from engine.tv_science_v3_pilot_audit import capacity_report
        m=[{"archive_count":100,"sample_count":10,"compressed_bytes":30000}]
        c=capacity_report(400000,m,50*1024**3)
        self.assertEqual(c["planning_bytes_per_packet"],8000)
        self.assertEqual(c["actual_feed_count"],1)
        self.assertEqual(c["scenarios"][-1]["max_m5_packets_day"],13824)
        self.assertEqual(c["scenarios"][-1]["d1_writes_day_lab_projection"],41472)
        self.assertEqual(capacity_report(400000,m,12*1024**3)["usable_before_review_bytes"],0)
        self.assertIsNone(capacity_report(0,[],50*1024**3)["scenarios"][-1]["days_until_review_estimate"])
