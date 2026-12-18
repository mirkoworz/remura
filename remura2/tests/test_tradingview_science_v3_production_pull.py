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
